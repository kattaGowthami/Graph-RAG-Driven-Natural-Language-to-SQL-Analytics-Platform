import { useState } from "react";
import { api } from "../api";
import type { Feedback } from "../types";

const CATEGORIES = [
  ["wrong_sql", "Wrong data / SQL"],
  ["wrong_chart", "Bad chart"],
  ["bad_insight", "Wrong insight"],
  ["slow", "Too slow"],
  ["other", "Other"],
] as const;

export default function FeedbackBar({ runId, initial }: { runId: string; initial: Feedback | null }) {
  const [rating, setRating] = useState<1 | -1 | null>(initial?.rating ?? null);
  const [open, setOpen] = useState(false);
  const [category, setCategory] = useState<string>(initial?.category ?? "wrong_sql");
  const [comment, setComment] = useState(initial?.comment ?? "");
  const [saved, setSaved] = useState(false);

  async function rate(r: 1 | -1) {
    if (rating === r) {
      await api.deleteFeedback(runId);
      setRating(null);
      setOpen(false);
      return;
    }
    setRating(r);
    setSaved(false);
    await api.putFeedback(runId, r, null, null);
    setOpen(r === -1);
  }

  async function submitDetail(e: React.FormEvent) {
    e.preventDefault();
    await api.putFeedback(runId, rating ?? -1, category, comment.trim() || null);
    setSaved(true);
    setOpen(false);
  }

  return (
    <span className="feedback">
      <button className={`thumb ${rating === 1 ? "on" : ""}`} title="Helpful" aria-pressed={rating === 1} onClick={() => rate(1)}>
        Helpful
      </button>
      <button className={`thumb ${rating === -1 ? "on" : ""}`} title="Not helpful" aria-pressed={rating === -1} onClick={() => rate(-1)}>
        Not right
      </button>
      {rating !== null && !open && (
        <button className="link small" onClick={() => setOpen(true)}>
          {saved || initial?.comment ? "Edit comment" : "Add comment"}
        </button>
      )}
      {open && (
        <form className="feedback-form" onSubmit={submitDetail}>
          {rating === -1 && (
            <select value={category} onChange={(e) => setCategory(e.target.value)}>
              {CATEGORIES.map(([v, l]) => (
                <option key={v} value={v}>
                  {l}
                </option>
              ))}
            </select>
          )}
          <input value={comment} onChange={(e) => setComment(e.target.value)} placeholder="What should be better?" />
          <button className="primary small">Send</button>
          <button type="button" className="link small" onClick={() => setOpen(false)}>
            Cancel
          </button>
        </form>
      )}
      {saved && <span className="muted small">Thanks!</span>}
    </span>
  );
}
