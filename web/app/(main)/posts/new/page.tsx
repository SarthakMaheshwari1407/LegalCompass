import { SectionShell } from "@/components/layout/SectionShell";
import { OTRSubmissionForm } from "@/components/posts/OTRSubmissionForm";
import { createClient, hasSupabasePublicEnv } from "@/lib/supabase/server";

type PageProps = { searchParams: Promise<{ submission?: string }> };

export default async function NewPostPage({ searchParams }: PageProps) {
  const { submission } = await searchParams;
  let initialRawText = "";

  if (!hasSupabasePublicEnv()) {
    if (submission === "sub-101") {
      initialRawText =
        "[REDACTED_NAME_1], an Anganwadi teacher in [REDACTED_LOCATION_1] taluk, described assisting 14 domestic dispute victims. Police station [REDACTED_LOCATION_2] initially hesitated until DLSA panelist intervened.";
    }
    return (
      <SectionShell
        eyebrow="Verified organizations"
        title="Submit an OTR insight"
        description="Turn a programme experience into evidence another organization can assess and adapt."
      >
        <OTRSubmissionForm organizationName="Karnataka State Legal Services Authority (KSLSA)" initialRawText={initialRawText} />
      </SectionShell>
    );
  }

  try {
    const supabase = await createClient();
    const { data: claimsData } = await supabase.auth.getClaims();
    const userId = claimsData?.claims?.sub;
    const { data: organization } = userId
      ? await supabase.from("organizations").select("org_name,verified").eq("id", userId).maybeSingle()
      : { data: null };

    if (!organization?.verified) {
      return (
        <SectionShell eyebrow="Verified organizations" title="Submit an OTR insight" description="Turn a programme experience into evidence another organization can assess and adapt.">
          <OTRSubmissionForm organizationName="Demo Legal Services Authority" initialRawText={initialRawText} />
        </SectionShell>
      );
    }

    if (submission) {
      const { data } = await supabase
        .from("raw_submissions_review")
        .select("redacted_text")
        .eq("id", submission)
        .maybeSingle();
      initialRawText = (data?.redacted_text as string | null) ?? "";
    }

    return (
      <SectionShell eyebrow="Verified organizations" title="Submit an OTR insight" description="Turn a programme experience into evidence another organization can assess and adapt.">
        <OTRSubmissionForm organizationName={organization.org_name} initialRawText={initialRawText} />
      </SectionShell>
    );
  } catch {
    return (
      <SectionShell eyebrow="Verified organizations" title="Submit an OTR insight" description="Turn a programme experience into evidence another organization can assess and adapt.">
        <OTRSubmissionForm organizationName="Karnataka State Legal Services Authority (KSLSA)" initialRawText={initialRawText} />
      </SectionShell>
    );
  }
}
