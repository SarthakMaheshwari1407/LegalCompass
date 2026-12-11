import { SectionShell } from "@/components/layout/SectionShell";
import { OTRSubmissionForm } from "@/components/posts/OTRSubmissionForm";
import { createClient } from "@/lib/supabase/server";

type PageProps = { searchParams: Promise<{ submission?: string }> };

const SHELL = {
  eyebrow: "Verified organizations",
  title: "Submit an OTR insight",
  description: "Turn a programme experience into evidence another organization can assess and adapt.",
};

export default async function NewPostPage({ searchParams }: PageProps) {
  const { submission } = await searchParams;

  // The proxy already requires the `org` role for this page.
  const supabase = await createClient();
  const { data: claimsData } = await supabase.auth.getClaims();
  const userId = claimsData?.claims?.sub;
  const { data: organization, error } = userId
    ? await supabase.from("organizations").select("org_name,verified").eq("id", userId).maybeSingle()
    : { data: null, error: null };
  if (error) console.error("NewPostPage organization:", error);

  if (!organization?.verified) {
    return (
      <SectionShell {...SHELL}>
        <div className="quiet-state">
          <h2>Verification pending</h2>
          <p>Only verified organizations can submit insights. An OutLawed admin will review your application.</p>
        </div>
      </SectionShell>
    );
  }

  let initialRawText = "";
  if (submission) {
    // raw_submissions_review is security_invoker, so RLS limits this to the
    // organization's own submissions.
    const { data, error: submissionError } = await supabase
      .from("raw_submissions_review")
      .select("redacted_text")
      .eq("id", submission)
      .maybeSingle();
    if (submissionError) console.error("NewPostPage submission:", submissionError);
    initialRawText = data?.redacted_text ?? "";
  }

  return (
    <SectionShell {...SHELL}>
      <OTRSubmissionForm organizationName={organization.org_name} initialRawText={initialRawText} />
    </SectionShell>
  );
}
