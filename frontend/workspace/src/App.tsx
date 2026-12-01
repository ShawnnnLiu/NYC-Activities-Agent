import { MapPin, Plus } from "lucide-react";
import { useEffect, useState } from "react";
import { Assistant } from "./components/Assistant";
import { BudgetWindow, ItineraryWindow } from "./components/PlanningWindows";
import { TripSetup } from "./components/TripSetup";
import { Button } from "./components/ui/button";
import { ApiError, createSession, getSession, postMessage, type MessageResponse, type Session, type Turn } from "./lib/api";
import { MAX_MESSAGE_LENGTH, composeInitialMessage, initialPresets, validatePresets } from "./lib/presets";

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
  const [state, setState] = useState<Session | MessageResponse | null>(null);
  const [turns, setTurns] = useState<Turn[]>([]);
  const [presets, setPresets] = useState(initialPresets);
  const [description, setDescription] = useState("");
  const [composer, setComposer] = useState("");
  const [starting, setStarting] = useState(false);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const started = Boolean(sessionId || restoreId);

  useEffect(() => {
    if (!restoreId) return;
    const controller = new AbortController();
    getSession(restoreId, controller.signal).then((session) => {
      if (controller.signal.aborted) return;
      setSessionId(session.session_id);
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

  async function startPlanning() {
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
      const session = await createSession();
      rememberSession(session.session_id);
      setSessionId(session.session_id);
      await send(session.session_id, text);
    } catch (reason) {
      setError(failureMessage(reason));
    } finally {
      setStarting(false);
    }
  }

  function newItinerary() {
    rememberSession(null);
    setRestoreId(null);
    setSessionId(null);
    setState(null);
    setTurns([]);
    setPresets(initialPresets);
    setDescription("");
    setComposer("");
    setError(null);
  }

  const plan = state?.plan ?? null;
  const workspaceMode = !started ? "setup" : plan ? "planning" : "conversation";

  return (
    <div className="app">
      <header className="app-bar">
        <div className="brand">
          <span className="brand-icon"><MapPin size={22} strokeWidth={2.4} aria-hidden="true" /></span>
          <span>NYC Activities Planner</span>
        </div>
        {started && (
          <Button size="sm" className="toolbar-action" onClick={newItinerary} disabled={starting || pending || restoring}>
            <Plus /> New itinerary
          </Button>
        )}
      </header>
      <main className={`workspace workspace--${workspaceMode}`}>
        <Assistant started={started} pending={starting || pending} restoring={restoring} turns={turns}
          description={description} composer={composer} setDescription={setDescription} setComposer={setComposer}
          error={started ? error : null} onRestore={restoreId && error ? retryRestore : undefined}
          onSend={() => {
            if (sessionId && composer.trim() && !pending && !starting) void send(sessionId, composer.trim());
          }} />
        {plan && (
          <div className="plan-stack">
            <BudgetWindow budget={plan.budget} />
            <ItineraryWindow plan={plan} constraints={state?.constraints ?? null}
              preferences={state?.preferences ?? []} />
          </div>
        )}
        {!started && <TripSetup presets={presets} onChange={setPresets} onStart={() => void startPlanning()} busy={starting} error={error} />}
      </main>
    </div>
  );
}
