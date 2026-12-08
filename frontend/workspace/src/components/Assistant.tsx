import { ChevronDown, ExternalLink, MessageCircle, MessageSquareText, Phone, Send } from "lucide-react";
import { useId, useLayoutEffect, useRef, useState, type FormEvent } from "react";
import type { SessionState, Turn } from "@/lib/api";
import { MAX_MESSAGE_LENGTH } from "@/lib/presets";
import { ExecutionDetails } from "./ExecutionDetails";
import { TripDetails } from "./TripDetails";
import { Button } from "./ui/button";
import { Textarea } from "./ui/input";
import { Window } from "./Window";

const startingIdeas = [
  ["Art and museums", "I’m interested in art and museums."],
  ["Markets and food", "I’d like to explore markets and try local food."],
  ["Parks and walks", "I’d enjoy parks, gardens, and walks."],
] as const;

function Introduction({ onIdea, disabled }: { onIdea: (text: string) => void; disabled: boolean }) {
  return (
    <div className="introduction">
      <div className="intro-sign" title="Brooklyn Bridge at blue hour, photographed by Mike Sinko">
        <h1>Plan your<br />New York trip</h1>
        <span className="intro-region">Manhattan &amp; Brooklyn</span>
      </div>
      <p>Build an itinerary for up to three days around what you like and what you want to spend.</p>
      <div className="starting-ideas" aria-label="Trip ideas">
        {startingIdeas.map(([label, text]) => (
          <Button variant="outline" size="sm" className="idea-button" key={label} disabled={disabled}
            onClick={() => onIdea(text)}>{label}</Button>
        ))}
      </div>
    </div>
  );
}

function EmergencyHelp() {
  return (
    <div className="support-actions" aria-label="Emergency help">
      <Button asChild size="sm">
        <a href="tel:911"><Phone aria-hidden="true" /> Call 911</a>
      </Button>
    </div>
  );
}

function CrisisHelp() {
  return (
    <div className="support-actions" aria-label="Crisis support">
      <Button asChild variant="outline" size="sm" className="support-link">
        <a href="tel:988"><Phone aria-hidden="true" /> Call 988</a>
      </Button>
      <Button asChild variant="outline" size="sm" className="support-link">
        <a href="sms:988"><MessageSquareText aria-hidden="true" /> Text 988</a>
      </Button>
      <Button asChild variant="outline" size="sm" className="support-link">
        <a href="https://988lifeline.org/chat/" target="_blank" rel="noreferrer">
          <ExternalLink aria-hidden="true" /> Chat at 988lifeline.org
        </a>
      </Button>
    </div>
  );
}

function TranscriptTurn({ turn, firstRequest }: { turn: Turn; firstRequest: boolean }) {
  const agent = turn.role === "agent";
  const collapsible = firstRequest && turn.text.length > 185;
  return (
    <article className={`turn turn--${turn.role}`}>
      <p className="turn-role">{agent ? "Assistant" : "You"}</p>
      {collapsible ? (
        <details className="turn-request">
          <summary>
            <span className="request-preview" aria-hidden="true">
              {turn.text.split(/(?<=[.!?])\s+/).slice(0, 2).join(" ")}
            </span>
            <span className="request-action"><ChevronDown size={15} aria-hidden="true" /> Full trip request</span>
          </summary>
          <div className="turn-text">{turn.text}</div>
        </details>
      ) : <div className="turn-text">{agent ? turn.text.replace(
        "Tap any choice in the panel to switch it.",
        "When available, activity alternatives are listed under each stop in the itinerary.",
      ) : turn.text}</div>}
      {agent && turn.outcome === "emergency" && <EmergencyHelp />}
      {agent && turn.outcome === "crisis" && <CrisisHelp />}
      {agent && turn.events.length > 0 && <ExecutionDetails events={turn.events} />}
    </article>
  );
}

export function Assistant({
  started, starting, pending, restoring, swapping, turns, description, composer, setDescription, setComposer,
  onSend, error, onRestore, trip,
}: {
  started: boolean;
  starting: boolean;
  pending: boolean;
  restoring: boolean;
  swapping: boolean;
  turns: Turn[];
  description: string;
  composer: string;
  setDescription: (value: string) => void;
  setComposer: (value: string) => void;
  onSend: () => void;
  error: string | null;
  onRestore?: () => void;
  trip: SessionState | null;
}) {
  const transcript = useRef<HTMLDivElement>(null);
  const input = useRef<HTMLTextAreaElement>(null);
  const composerInput = useRef<HTMLTextAreaElement>(null);
  const followLatest = useRef(true);
  const [awayFromLatest, setAwayFromLatest] = useState(false);
  const [detailsOpen, setDetailsOpen] = useState(false);
  const tripDetailsId = useId();

  useLayoutEffect(() => {
    if (!started) {
      followLatest.current = true;
      setAwayFromLatest(false);
      setDetailsOpen(false);
      return;
    }
    const field = composerInput.current;
    if (field) {
      field.style.height = "auto";
      field.style.height = `${field.scrollHeight + field.offsetHeight - field.clientHeight}px`;
    }
    const log = transcript.current;
    if (log && followLatest.current) log.scrollTop = log.scrollHeight;
  }, [composer, pending, started, turns]);

  useLayoutEffect(() => {
    const log = transcript.current;
    if (!log) return;
    const observer = new ResizeObserver(() => {
      if (followLatest.current) log.scrollTop = log.scrollHeight;
    });
    observer.observe(log);
    return () => observer.disconnect();
  }, [started]);

  function updateScrollPosition() {
    const log = transcript.current;
    if (!log) return;
    followLatest.current = log.scrollHeight - log.clientHeight - log.scrollTop < 48;
    setAwayFromLatest(!followLatest.current);
  }

  function jumpToLatest() {
    followLatest.current = true;
    setAwayFromLatest(false);
    const log = transcript.current;
    if (log) log.scrollTop = log.scrollHeight;
  }

  function addIdea(text: string) {
    const current = description.trim();
    if (!current.includes(text)) {
      const next = current ? `${current}\n${text}` : text;
      if (next.length <= MAX_MESSAGE_LENGTH) setDescription(next);
    }
    input.current?.focus();
  }

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    jumpToLatest();
    onSend();
  }

  return (
    <Window title="Assistant" icon={MessageCircle} className="assistant-window"
      action={started && (
        <Button variant="outline" size="sm" aria-expanded={detailsOpen} aria-controls={tripDetailsId}
          onClick={() => setDetailsOpen((open) => !open)}>Trip context</Button>
      )}>
      {started ? (
        <>
          <TripDetails id={tripDetailsId} open={detailsOpen} constraints={trip?.constraints ?? null}
            preferences={trip?.preferences ?? []} request={turns[0]?.role === "user" ? turns[0].text : undefined} />
          <div className="panel-scroll transcript" ref={transcript} role="log" aria-label="Conversation"
            onScroll={updateScrollPosition}>
            {restoring && <p className="quiet-status">Restoring your itinerary…</p>}
            {!restoring && !turns.length && !pending && !error && (
              <p className="quiet-status">Tell the assistant what you’d like to do.</p>
            )}
            {turns.map((turn, index) => <TranscriptTurn key={turn.id} turn={turn}
              firstRequest={index === 0 && turn.role === "user"} />)}
            {pending && (
              <p className="pending-turn" role="status">
                <span className="pending-dots" aria-hidden="true"><i /><i /><i /></span>
                {starting ? "Planning your trip…" : "Working on your message…"}
              </p>
            )}
          </div>
          <form className="composer" onSubmit={submit}>
            {awayFromLatest && (
              <Button variant="outline" size="sm" className="jump-latest" onClick={jumpToLatest}>
                Latest message
              </Button>
            )}
            {error && (
              <div className="assistant-error">
                <p role="alert">{error}</p>
                {onRestore && <Button variant="outline" size="sm" onClick={onRestore}>Retry restore</Button>}
              </div>
            )}
            <div className="composer-row">
              <Textarea ref={composerInput} aria-label="Message the assistant" placeholder="Ask a question or refine your plan…"
                rows={1} maxLength={MAX_MESSAGE_LENGTH} value={composer}
                onChange={(event) => setComposer(event.target.value)}
                onKeyDown={(event) => {
                  if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) {
                    event.preventDefault();
                    if (!pending && !restoring && !swapping && !onRestore) event.currentTarget.form?.requestSubmit();
                  }
                }}
                disabled={restoring || Boolean(onRestore)}
              />
              <Button type="submit" size="icon" aria-label="Send message"
                disabled={!composer.trim() || pending || restoring || swapping || Boolean(onRestore)}><Send /></Button>
            </div>
            <p className="composer-shortcuts">Enter to send <span aria-hidden="true">·</span> Shift + Enter for a new line</p>
          </form>
        </>
      ) : (
        <>
          <div className="panel-scroll intro-scroll"><Introduction onIdea={addIdea} disabled={pending} /></div>
          <div className="intro-composer">
            <label htmlFor="trip-description">What would you like to do?</label>
            <Textarea id="trip-description" ref={input} rows={3} maxLength={MAX_MESSAGE_LENGTH}
              placeholder="An easy afternoon with a good bookstore, something outdoors, and a cheap bite…"
              value={description} onChange={(event) => setDescription(event.target.value)} disabled={pending} />
            <p>Sent with your trip details when you start planning.</p>
          </div>
        </>
      )}
    </Window>
  );
}
