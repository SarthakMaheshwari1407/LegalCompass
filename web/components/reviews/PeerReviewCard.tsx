import { AlertTriangle, BadgeCheck, HelpCircle, Lightbulb, ShieldAlert, ThumbsUp } from "lucide-react";

export type PeerReview = {
  id: string;
  strength: string | null;
  concern: string | null;
  missingContext: string | null;
  risk: string | null;
  recommendation: string | null;
  createdAt: string;
  reviewerName: string;
};

const SECTIONS = [
  { key: "strength", label: "Strength", icon: ThumbsUp, badgeClass: "peer-badge-strength" },
  { key: "concern", label: "Concern", icon: AlertTriangle, badgeClass: "peer-badge-concern" },
  { key: "missingContext", label: "Missing context", icon: HelpCircle, badgeClass: "peer-badge-missingContext" },
  { key: "risk", label: "Risk", icon: ShieldAlert, badgeClass: "peer-badge-risk" },
  { key: "recommendation", label: "Recommendation", icon: Lightbulb, badgeClass: "peer-badge-recommendation" },
] as const;

/**
 * Structured critique from a verified peer reviewer — deliberately not a
 * comment. The fixed sections are what make reviews comparable across
 * insights instead of five different people's freeform opinions.
 */
export function PeerReviewCard({ review }: { review: PeerReview }) {
  return (
    <article className="peer-review peer-review-card">
      <header className="peer-review-header">
        <div className="peer-reviewer-info">
          <BadgeCheck size={16} className="peer-verified-icon" aria-hidden="true" />
          <strong className="peer-reviewer-name">{review.reviewerName}</strong>
          <span className="peer-verified-pill">Verified Peer Reviewer</span>
        </div>
        <time dateTime={review.createdAt} className="peer-review-date">
          {new Date(review.createdAt).toLocaleDateString("en-IN", {
            day: "numeric",
            month: "short",
            year: "numeric",
          })}
        </time>
      </header>

      <div className="peer-review-grid">
        {SECTIONS.map(({ key, label, icon: Icon, badgeClass }) => {
          const value = review[key];
          if (!value) return null;
          return (
            <div key={key} className={`peer-review-section peer-review-box peer-review-${key} peer-review-box-${key}`}>
              <div className={`peer-review-title ${badgeClass}`}>
                <Icon size={16} className="peer-title-icon" aria-hidden="true" />
                <strong className="peer-title-text">{label}</strong>
              </div>
              <p className="peer-review-content">{value}</p>
            </div>
          );
        })}
      </div>
    </article>
  );
}

