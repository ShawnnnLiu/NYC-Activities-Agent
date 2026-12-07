import { MapPin, Plus } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { Assistant } from "./components/Assistant";
import { BudgetWindow, ItineraryWindow } from "./components/PlanningWindows";
import { SavedMemory } from "./components/Profiles";
import { TripSetup } from "./components/TripSetup";
import { Button } from "./components/ui/button";
import { ApiError, createSession, getSession, postMessage, postSwap, type SessionState, type SwapRequest, type Turn } from "./lib/api";
import { MAX_MESSAGE_LENGTH, composeInitialMessage, initialPresets, validatePresets, type Presets } from "./lib/presets";
import { swapBlockReason } from "./lib/swaps";

const SESSION_KEY = "planner.session_id";

function storedSession() {
  try {
    return localStorage.getItem(SESSION_KEY);
  } catch {
    return null;
  }
}

function rememberSession(id: string | null) {
  try {
    if (id) localStorage.setItem(SESSION_KEY, id);
    else localStorage.removeItem(SESSION_KEY);
  } catch {
    // The current session still works when storage is unavailable.
  }
}

function failureMessage(error: unknown) {
  return error instanceof ApiError ? error.message : "The planner could not be reached. Check the connection and try again.";
}

export function App() {
  const [restoreId, setRestoreId] = useState(storedSession);
  const [restoreAttempt, setRestoreAttempt] = useState(0);
  const [restoring, setRestoring] = useState(Boolean(restoreId));
  const [sessionId, setSessionId] = useState<string | null>(null);
  const [selectedProfileId, setSelectedProfileId] = useState<string | null>(null);
  const [linkedProfileId, setLinkedProfileId] = useState<string | null>(null);
  const [profileBusy, setProfileBusy] = useState(false);
  const [profileDeleted, setProfileDeleted] = useState(false);
  const newItineraryButton = useRef<HTMLButtonElement>(null);
  const [state, setState] = useState<SessionState | null>(null);
  const [turns, setTurns] = useState<Turn[]>([]);
  const [presets, setPresets] = useState(initialPresets);
  const [description, setDescription] = useState("");
  const [composer, setComposer] = useState("");
  const [starting, setStarting] = useState(false);
  const [enteredFromSetup, setEnteredFromSetup] = useState(false);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [swapping, setSwapping] = useState(false);
  const [swapFeedback, setSwapFeedback] = useState<{ text: string; error: boolean } | null>(null);
  const started = Boolean(sessionId || restoreId);

  useEffect(() => {
    if (!restoreId) return;
    const controller = new AbortController();
    getSession(restoreId, controller.signal).then((session) => {
      if (controller.signal.aborted) return;
      setSessionId(session.session_id);
      setLinkedProfileId(session.profile_id);
      setState(session);
      setTurns(session.turns);
      setError(null);
      setRestoring(false);
      setRestoreId(null);
    }).catch((reason: unknown) => {
      if (controller.signal.aborted) return;
      setRestoring(false);
      if (reason instanceof ApiError && reason.status === 404) {
        rememberSession(null);
        setRestoreId(null);
        setError("That itinerary is no longer available. You can start a new one.");
      } else {
        setError(failureMessage(reason));
      }
    });
    return () => controller.abort();
  }, [restoreId, restoreAttempt]);

  useEffect(() => {
    if (profileDeleted && !profileBusy) newItineraryButton.current?.focus();
  }, [profileDeleted, profileBusy]);

  function retryRestore() {
    setRestoring(true);
    setError(null);
    setRestoreAttempt((attempt) => attempt + 1);
  }

  async function send(id: string, text: string) {
    const outgoing: Turn = { id: `outgoing-${turns.length}`, text, role: "user", outcome: null, events: [] };
    setTurns((previous) => [...previous, outgoing]);
    setComposer("");
    setError(null);
    setSwapFeedback(null);
    setPending(true);
    try {
      const reply = await postMessage(id, text);
      setState(reply);
      setTurns((previous) => [...previous, {
        id: reply.turn_id, text: reply.text, role: "agent", outcome: reply.outcome, events: reply.events,
      }]);
      if (reply.outcome === "error") setComposer((draft) => draft || text);
    } catch (reason) {
      if (!(reason instanceof ApiError)) {
        const restored = await getSession(id).catch(() => null);
        const previousUser = restored?.turns.at(-2);
        const lastTurn = restored?.turns.at(-1);
        if (restored && restored.turns.length > turns.length && previousUser?.role === "user" &&
          previousUser.text === text && lastTurn?.role === "agent") {
          setLinkedProfileId(restored.profile_id);
          setState(restored);
          setTurns(restored.turns);
          if (lastTurn.outcome === "error") setComposer((draft) => draft || text);
          return;
        }
      }
      setTurns((previous) => previous.filter((turn) => turn.id !== outgoing.id));
      setComposer((draft) => draft || text);
      setError(failureMessage(reason));
    } finally {
      setPending(false);
    }
  }

  async function swapActivity(swap: SwapRequest) {
    const displayedPlan = state?.plan;
    if (!sessionId || !displayedPlan || starting || pending || restoring || swapping || profileBusy) return;
    setSwapping(true);
    setSwapFeedback(null);

    async function refresh(id: string) {
      const session = await getSession(id);
      setLinkedProfileId(session.profile_id);
      setState(session);
      setTurns(session.turns);
      return session;
    }

    let submitted = false;
    try {
      // Constraints and history can change without advancing the plan version.
      const latest = await refresh(sessionId);
      const plan = latest.plan;
      if (plan?.plan_id !== displayedPlan.plan_id || plan.version !== swap.plan_version) {
        setSwapFeedback({ text: "The itinerary changed. Review the latest plan before choosing an alternative.", error: true });
        return;
      }
      const reason = swapBlockReason(plan, latest.constraints, latest.turns);
      if (reason) {
        setSwapFeedback({ text: reason, error: true });
        return;
      }
      const slot = plan.days.find((day) => day.date === swap.date)?.slots.find((item) => item.slot_id === swap.slot_id);
      if (!slot?.options.some((option) => option.candidate_id === swap.candidate_id && option.swap_safe)
        || slot.selected === swap.candidate_id) {
        setSwapFeedback({ text: "That alternative is no longer available for this activity.", error: true });
        return;
      }
      submitted = true;
      const result = await postSwap(sessionId, swap);
      setState({ ...latest, plan: result.plan });
      setSwapFeedback({ text: "Activity swapped. Itinerary and budget updated.", error: false });
    } catch (reason) {
      const ambiguous = !(reason instanceof ApiError) || reason.status >= 500;
      if (submitted && (ambiguous || reason.status === 409)) {
        await refresh(sessionId).catch(() => null);
      }
      const text = submitted && ambiguous
        ? "The swap could not be confirmed. Review the current itinerary before trying again."
        : failureMessage(reason);
      setSwapFeedback({ text, error: true });
    } finally {
      setSwapping(false);
    }
  }

  async function startPlanning(presets: Presets) {
    if (starting) return;
    const validation = validatePresets(presets);
    if (validation) {
      setError(validation);
      return;
    }
    const text = composeInitialMessage(presets, description);
    if (text.length > MAX_MESSAGE_LENGTH) {
      setError("Shorten your description so it fits with your trip details in one message.");
      return;
    }
    setStarting(true);
    setError(null);
    try {
      const session = await createSession(selectedProfileId);
      rememberSession(session.session_id);
      setEnteredFromSetup(true);
      setSessionId(session.session_id);
      setLinkedProfileId(session.profile_id);
      await send(session.session_id, text);
    } catch (reason) {
      setError(selectedProfileId && reason instanceof ApiError && [404, 422].includes(reason.status)
        ? "This profile could not be linked. Choose another saved profile or select Guest."
        : failureMessage(reason));
    } finally {
      setStarting(false);
    }
  }

  function newItinerary() {
    rememberSession(null);
    setRestoreId(null);
    setSessionId(null);
    setSelectedProfileId(null);
    setLinkedProfileId(null);
    setProfileDeleted(false);
    setEnteredFromSetup(false);
    setState(null);
    setTurns([]);
    setPresets(initialPresets);
    setDescription("");
    setComposer("");
    setError(null);
    setSwapFeedback(null);
  }

  const plan = state?.plan ?? null;
  const workspaceMode = !started ? "setup" : plan ? "planning" : "conversation";
  const swapHold = plan && state ? swapBlockReason(plan, state.constraints, turns) : null;
  const tripBusy = starting || pending || restoring || swapping;
  const memoryRevision = [...turns].reverse().find((turn) => turn.events.some((event) =>
    event.kind === "memory" && event.status === "ok"))?.id;

  return (
    <div className="app">
      <header className={`app-bar${linkedProfileId ? " app-bar--linked" : ""}`}>
        <div className="brand">
          <span className="brand-icon"><MapPin size={22} strokeWidth={2.4} aria-hidden="true" /></span>
          <span>NYC Activities Planner</span>
        </div>
        {started && (
          <div className="toolbar-actions">
            {linkedProfileId && (
              <SavedMemory key={linkedProfileId} id={linkedProfileId} revision={memoryRevision} tripBusy={tripBusy}
                onBusy={setProfileBusy} onDelete={() => {
                  setLinkedProfileId(null);
                  setProfileDeleted(true);
                }} />
            )}
            <Button ref={newItineraryButton} size="sm" className="toolbar-action" onClick={newItinerary} disabled={tripBusy || profileBusy}>
              <Plus /> New itinerary
            </Button>
          </div>
        )}
      </header>
      <div className="sr-only" role="status">{profileDeleted && "Profile deleted. This trip and its transcript were kept."}</div>
      <main className={`workspace workspace--${workspaceMode}${enteredFromSetup ? " workspace--from-setup" : ""}`}>
        <Assistant started={started} starting={starting} pending={starting || pending} restoring={restoring} swapping={swapping || profileBusy} turns={turns} trip={state}
          description={description} composer={composer} setDescription={setDescription} setComposer={setComposer}
          error={started ? error : null} onRestore={restoreId && error ? retryRestore : undefined}
          onSend={() => {
            if (sessionId && composer.trim() && !tripBusy && !profileBusy) void send(sessionId, composer.trim());
          }} />
        {plan && (
          <div className="plan-stack">
            <BudgetWindow plan={plan} />
            <ItineraryWindow plan={plan} constraints={state?.constraints ?? null} preferences={state?.preferences ?? []}
              swapDisabled={tripBusy || profileBusy || Boolean(swapHold)} swapHold={swapHold}
              swapping={swapping} feedback={swapFeedback} onSwap={swapActivity} />
          </div>
        )}
        {!started && <TripSetup presets={presets} onChange={setPresets} onStart={(values) => void startPlanning(values)} busy={starting} error={error}
          profileId={selectedProfileId} onProfileSelect={(id) => { setSelectedProfileId(id); setError(null); }} />}
      </main>
    </div>
  );
}
