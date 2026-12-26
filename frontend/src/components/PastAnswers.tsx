import type { PastAnswer } from "../types";

export const askedOn = (iso: string) =>
  new Date(iso).toLocaleDateString(undefined, { weekday: "short", day: "numeric", month: "short", year: "numeric" });

interface Props {
  answers: PastAnswer[];
  onOpen: (a: PastAnswer) => void;
  onAsk: (question: string) => void;
}

/** Old answers found for "what did we find about ...?". The date comes first: these are not today's numbers. */
export default function PastAnswers({ answers, onOpen, onAsk }: Props) {
  return (
    <ul className="past">
      {answers.map((a) => (
        <li key={a.run_id} className="card">
          <time dateTime={a.asked_at}>{askedOn(a.asked_at)}</time>
          <h2>{a.question}</h2>
          {a.session_title !== a.question && <p className="muted small">In “{a.session_title}”</p>}
          <p className="past-answer">{a.answer}</p>
          <div className="past-actions">
            <button className="secondary" onClick={() => onOpen(a)}>Open report</button>
            {a.ask_again && (
              <button className="secondary" title="Ask it again with the data as it is now" onClick={() => onAsk(a.ask_again!)}>
                Run again
              </button>
            )}
          </div>
        </li>
      ))}
    </ul>
  );
}
