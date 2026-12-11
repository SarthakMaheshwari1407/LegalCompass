import { BadgeCheck, BookOpenText, CircleGauge } from "lucide-react";
import Link from "next/link";

import { formatCompactNumber } from "@/lib/utils";
import type { OrganizationSummary } from "@/types/insight";

export function OrganizationHoverCard({
  organization,
}: {
  organization: OrganizationSummary;
}) {
  const orgUrl = `/organizations/${organization.id}`;

  return (
    <span className="org-hover-root" tabIndex={0}>
      <Link href={orgUrl} className="org-name-line org-link-active" aria-label={`View ${organization.name} profile`}>
        <span>{organization.name}</span>
        {organization.verified ? (
          <BadgeCheck className="verified-icon" size={16} aria-label="Verified organization" />
        ) : null}
      </Link>

      <span className="org-preview" role="tooltip">
        <Link href={orgUrl} className="org-preview-head-link">
          <span className="org-preview-head">
            <span className="org-avatar">{organization.name.slice(0, 2).toUpperCase()}</span>
            <span>
              <strong>{organization.name}</strong>
              <small>
                {organization.verified ? "Verified by OutLawed India" : "Verification pending"}
              </small>
            </span>
          </span>
        </Link>
        <span className="org-preview-stats">
          <span>
            <BookOpenText size={15} />
            <strong>{formatCompactNumber(organization.publishedInsightCount)}</strong>
            published
          </span>
          <span>
            <CircleGauge size={15} />
            <strong>{organization.usefulPercentage ?? "—"}%</strong>
            useful
          </span>
        </span>
      </span>
    </span>
  );
}
