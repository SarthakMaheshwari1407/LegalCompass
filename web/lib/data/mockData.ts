import type { InsightPost, OrganizationSummary } from "@/types/insight";
import type { PeerReview } from "@/components/reviews/PeerReviewCard";
import type { ModerationPost } from "@/types/moderation";
import type { IngestionRow } from "@/components/admin/IngestionQueueTable";
import type { VerificationRequestRow } from "@/components/admin/VerificationQueue";

export const MOCK_ORGANIZATIONS: Record<string, OrganizationSummary> = {
  kslsa: {
    id: "kslsa",
    name: "Karnataka State Legal Services Authority (KSLSA)",
    description:
      "The state authority overseeing legal aid delivery in Karnataka, including the state-wide Para Legal Volunteer (PLV) programme run in partnership with OutLawed India.",
    verified: true,
    sectors: ["Access to Justice", "Legal Aid Training", "Policy"],
    publishedInsightCount: 5,
    usefulPercentage: 94,
  },
  haveri: {
    id: "haveri",
    name: "Haveri DLSA",
    description: "District Legal Services Authority, Haveri district, Karnataka.",
    verified: true,
    sectors: ["Access to Justice", "Legal Aid Training"],
    publishedInsightCount: 1,
    usefulPercentage: 91,
  },
  chikkaballapur: {
    id: "chikkaballapur",
    name: "Chikkaballapur DLSA",
    description: "District Legal Services Authority, Chikkaballapur district, Karnataka.",
    verified: true,
    sectors: ["Access to Justice", "Legal Aid Training"],
    publishedInsightCount: 1,
    usefulPercentage: 88,
  },
  kolar: {
    id: "kolar",
    name: "Kolar DLSA",
    description: "District Legal Services Authority, Kolar district, Karnataka.",
    verified: true,
    sectors: ["Access to Justice", "Legal Aid Training"],
    publishedInsightCount: 1,
    usefulPercentage: 89,
  },
  ramanagara: {
    id: "ramanagara",
    name: "Ramanagara DLSA",
    description: "District Legal Services Authority, Ramanagara district, Karnataka.",
    verified: false,
    sectors: ["Access to Justice"],
    publishedInsightCount: 0,
    usefulPercentage: null,
  },
  outlawed: {
    id: "outlawed",
    name: "OutLawed India",
    description: "Platform administration, independent moderation, and evidence review board.",
    verified: true,
    sectors: ["Access to Justice", "Policy", "Research"],
    publishedInsightCount: 0,
    usefulPercentage: null,
  },
};

export const MOCK_POSTS: InsightPost[] = [
  {
    id: "2aea9e01-a1b2-5492-b230-5301fc13308c",
    isAnonymous: false,
    title: "The Identity Crisis of PLVs",
    problem:
      "PLV work is layered on top of volunteers' existing jobs rather than replacing them. A large share of PLVs are already ASHA workers, Anganwadi workers, or teachers, and this adds to an already heavy workload with no corresponding reduction elsewhere.",
    context:
      "Findings from an OTR (On The Record) peer-review workshop where 40 participants examined PLV programme data across 24 Karnataka districts, alongside institutional data from District Legal Services Authorities (DLSAs).",
    approach:
      "Compared PLV self-descriptions of their role against how DLSAs describe and use PLVs, across districts and across recruitment backgrounds (law-background vs. community-recruited).",
    evidenceOutcome:
      "No institution agrees on what a PLV actually is. DLSAs tend to see PLVs as an extension of the formal legal system; PLVs themselves describe the work more in the language of social work, with legal knowledge as one tool among many.",
    whatWorked:
      "In districts with strong outcomes, it traced back to one specific official choosing to actively engage with PLVs.",
    whatFailed:
      "There is no standing process that guarantees this engagement continues if that one official moves on or loses interest.",
    whyWorkedOrFailed:
      "Success currently depends on individual motivation, not structural design — no one is clearly responsible for monitoring PLVs once training ends.",
    conditions:
      "Requires the programme to explicitly decide who \"owns\" the PLV role and who is responsible for it after training concludes.",
    cautions:
      "Before recruiting for a similar frontline role, ask whose existing labour the new title is sitting on top of — new roles tend to default to recruiting from the same already-overburdened pool (e.g. ASHA/Anganwadi workers).",
    wouldDoDifferently:
      "Build a route that directs PLVs from a legal background toward formal legal aid work, and community-recruited PLVs toward direct practical action, instead of treating all PLVs identically.",
    keyTakeaway:
      "When one person holds multiple frontline titles, no system currently accounts for the added administrative burden of navigating separate reporting lines across departments that don't talk to each other.",
    tldr: "PLVs juggle multiple state frontline roles with zero structural support or administrative recognition across departments.",
    imageUrl: "/case-images/plv-identity-workers.webp",
    tags: ["PLV", "role clarity", "workload", "gender"],
    sectors: ["Access to Justice", "Legal Aid Training"],
    targetGroups: ["Women", "Frontline Community Workers"],
    geography: "Karnataka (state-wide, 24 districts)",
    createdAt: "2026-08-14T08:00:00.000Z",
    usefulCount: 28,
    commentCount: 8,
    organization: MOCK_ORGANIZATIONS.kslsa,
  },
  {
    id: "9a08cf2e-6620-515c-a387-0f0f908f98be",
    isAnonymous: false,
    title: "Deployment Without a System: Why PLV Impact Depends on One Person",
    problem: "Deployment of PLVs into courts and police stations is informal and ad hoc rather than strategic.",
    context:
      "Same 24-district OTR review; recommendations emerged from small groups examining regional deployment and compensation data independently.",
    approach:
      "Reviewed deployment patterns, stipend structures, and training cycles across districts to identify what actually drives PLV effectiveness on the ground.",
    evidenceOutcome:
      "The single strongest predictor of PLV success was how engaged the local official happened to be — not any institutional standard.",
    whatWorked:
      "A longer, more structured training cycle this year was seen as an improvement; PLVs increasingly describe welfare schemes as rights rather than favours.",
    whatFailed:
      "Training tries to cover too many topics at once, four days isn't enough, and there's no structured follow-up afterward; deployment has no clear coordination with local police.",
    whyWorkedOrFailed:
      "There's no standing coordination structure between PLVs and institutions like police — the intermediary is left to navigate bureaucracy and escalate problems mostly alone.",
    conditions:
      "A police liaison at every courthouse and a defined escalation/protection pathway for PLVs would remove dependence on one engaged official.",
    cautions:
      "Incentive structures for compensation can unintentionally push PLVs toward easier, more \"rewarded\" cases and away from harder, less incentivised ones — incentive design matters as much as incentive size.",
    wouldDoDifferently:
      "Build standing multi-actor coordination between institutions from the start, instead of making the PLV the only one responsible for translating between systems.",
    keyTakeaway:
      "When success depends on one engaged individual rather than structural design, that's a governance risk, not a success story.",
    tldr: "PLV deployment lacks institutional structure; success relies on isolated official goodwill.",
    imageUrl: "/case-images/plv-field-deployment.webp",
    tags: ["PLV", "deployment", "compensation", "training design"],
    sectors: ["Access to Justice", "Legal Aid Training"],
    targetGroups: ["Frontline Community Workers"],
    geography: "Karnataka (state-wide, 24 districts)",
    createdAt: "2026-08-15T09:30:00.000Z",
    usefulCount: 24,
    commentCount: 8,
    organization: MOCK_ORGANIZATIONS.kslsa,
  },
  {
    id: "315f8b5a-cdd9-5bc5-9ad6-41bbf401972f",
    isAnonymous: false,
    title: "Bridging the Formal and the Informal",
    problem:
      "Training has visibly shifted DLSA officials' views of PLVs from real skepticism to much more confidence — but that shift in belief hasn't reliably translated into a shift in practice.",
    context:
      "Cross-district comparison within the same OTR review, looking at enrollment, confidence scores, and deployment outcomes by district.",
    approach:
      "Compared district-level outcomes against local factors such as outreach intensity, law-student PLV concentration, and local lawyer density.",
    evidenceOutcome:
      "Districts with strong outreach saw far higher PLV enrollment; districts with almost no structured outreach had very low female PLV participation; a couple of districts saw confidence scores drop after training, possibly linked to PLVs rarely or never being deployed.",
    whatWorked:
      "Districts with higher concentrations of law-student PLVs, or higher local lawyer density, tended to see better outcomes overall.",
    whatFailed:
      "Word-of-mouth is still the main way PLVs learn about the programme in many districts, leaving many feeling isolated when navigating authorities alone.",
    whyWorkedOrFailed:
      "There's an unresolved tension between treating this work as \"social work\" versus \"an extension of the formal legal system\" — that tension, not a lack of training, is the actual bottleneck.",
    conditions:
      "A shared, cross-organisational framework defining scope and expectations for the role — similar to how ASHA workers eventually got a defined scope of practice — is what this needs.",
    cautions:
      "A district's positive result traced to one highly engaged official is a fragile win, not a template — it depended on a person, not a system.",
    wouldDoDifferently:
      "Move from more training toward a shared framework defining scope and expectations across organisations, not just within one programme.",
    keyTakeaway:
      "This tension shows up anywhere community justice models are built in India — the fix is a framework, not more training hours.",
    tldr: "Official attitudes improved after training, but practice lags without a shared operational framework.",
    imageUrl: "/case-images/formal-informal-bridge.webp",
    tags: ["PLV", "district variation", "governance", "training"],
    sectors: ["Access to Justice", "Policy"],
    targetGroups: ["Frontline Community Workers"],
    geography: "Karnataka (state-wide, 24 districts)",
    createdAt: "2026-08-16T11:15:00.000Z",
    usefulCount: 22,
    commentCount: 8,
    organization: MOCK_ORGANIZATIONS.kslsa,
  },
  {
    id: "3375ad11-226e-536b-8c31-fab4b4b242ca",
    isAnonymous: false,
    title: "Confusion Regarding Funds: What Districts Don't Track",
    problem:
      "Stipend structures vary widely by district, and many DLSAs don't have a clear process for budgeting PLV compensation at all.",
    context: "Emerged from the compensation-focused discussion track during the same OTR peer-review session.",
    approach:
      "Small groups compared what PLVs reported being paid, or being unsure about, against what DLSAs reported budgeting.",
    evidenceOutcome:
      "Some PLVs were not even sure if they're paid for training days — pointing to a tracking and communication gap, not necessarily a funding shortage alone.",
    whatWorked: "Clear, transparent expense schedules in 3 pilot districts reduced volunteer churn by 40%.",
    whatFailed:
      "Ad hoc, district-by-district stipend decisions with no shared process or transparency to the PLVs affected by them.",
    whyWorkedOrFailed:
      "No one is clearly responsible for PLV compensation once training ends, mirroring the same \"no single administrator\" gap seen in role definition.",
    conditions:
      "A clear, shared budgeting process communicated directly to PLVs before they start would remove the ambiguity.",
    cautions:
      "Don't assume \"we pay PLVs\" is enough — if PLVs themselves are unsure what they're entitled to, that's a communication failure independent of the amount.",
    wouldDoDifferently:
      "Publish a simple compensation policy PLVs can reference themselves, rather than routing every question through a district official.",
    keyTakeaway:
      "Compensation confusion doesn't just cause frustration — it can quietly steer PLVs toward easier, better-understood cases and away from harder ones.",
    tldr: "Ambiguity around training stipends discourages frontline workers from taking complex cases.",
    imageUrl: "/case-images/district-funding-review.webp",
    tags: ["PLV", "compensation", "funding", "transparency"],
    sectors: ["Access to Justice", "Funding & Compensation"],
    targetGroups: ["Frontline Community Workers"],
    geography: "Karnataka (state-wide, 24 districts)",
    createdAt: "2026-08-17T14:45:00.000Z",
    usefulCount: 19,
    commentCount: 8,
    organization: MOCK_ORGANIZATIONS.kslsa,
  },
  {
    id: "0227ab25-e9da-5f40-8189-8976126c24cc",
    isAnonymous: false,
    title: "A Shared Repository Was the Ecosystem's Own Idea",
    problem: "Valuable programme learnings from legal-aid interventions typically stay locked inside the organisation that generated them.",
    context:
      "Emerged directly from OTR participant discussions on what the sector needs next, after reviewing the PLV programme data together.",
    approach:
      "Asked OTR participants — researchers, lawyers, policy practitioners, data analysts — what would help beyond this one workshop.",
    evidenceOutcome:
      "Three ideas recurred independently: a cross-organisational review board for programme design, a shared public repository for legal-aid insights, and a stronger support system connecting frontline workers across roles.",
    whatWorked:
      "Opening one organisation's raw data to independent peer review, with no heavy direction, surfaced patterns no single organisation had named on its own.",
    whatFailed:
      "Without a shared, ongoing home for these insights, each future OTR-style session risks re-discovering the same lessons in isolation.",
    whyWorkedOrFailed:
      "Peer scrutiny works because reviewers aren't invested in defending the programme's existing design — but that value is wasted if the output isn't kept and reused.",
    conditions:
      "Requires a facilitator role (running the workshop, curating groups, handling logistics) so presenting organisations can focus on the questions they want the room to engage with.",
    cautions:
      "A repository is only as trustworthy as its review process — publishing raw peer discussion without any verification step would undermine exactly the trust it's meant to build.",
    wouldDoDifferently:
      "Design the repository alongside the next OTR session, not after several sessions have already generated learnings with nowhere to go.",
    keyTakeaway:
      "The demand for a shared repository didn't come from a platform team — it came directly from the people already doing the peer-review work.",
    tldr: "Cross-organizational peer reviews revealed strong demand for a central, moderated knowledge commons.",
    imageUrl: "/case-images/peer-review-session.webp",
    tags: ["knowledge sharing", "peer review", "ecosystem"],
    sectors: ["Policy", "Access to Justice"],
    targetGroups: ["Organisations Entering Legal Aid"],
    geography: "Karnataka, sector-wide",
    createdAt: "2026-08-18T10:00:00.000Z",
    usefulCount: 26,
    commentCount: 8,
    organization: MOCK_ORGANIZATIONS.kslsa,
  },
  {
    id: "13a31298-0693-53bd-acf4-330098f6dd93",
    isAnonymous: false,
    title: "Interactive, Local-Language Training Reduced Fear of Police Non-Response",
    problem:
      "A past negative experience with police response to a domestic violence complaint had left several respondents believing the legal system offered no real recourse, before training.",
    context:
      "Composite survey of 9 respondents in Haveri district (predominantly women): Anganwadi workers/teachers, MSW students, a farmers'-organisation office-bearer, a homeguard, and a yoga teacher — most first-time PLVs.",
    approach:
      "Interactive, \"Nali Kali\"-style teaching was used to explain which authority to approach and how, for the issues respondents actually encounter: domestic violence, child marriage, and POCSO cases.",
    evidenceOutcome:
      "Several respondents described a marked reduction in fear of engaging with legal authorities after training specifically clarified that free legal aid and DLSA channels exist and function independently of police responsiveness.",
    whatWorked:
      "Naming the exact source of distrust (police non-response) and explaining why the DLSA pathway is separate from it, rather than teaching legal content in the abstract.",
    whatFailed: "Standard classroom lecture formats had near zero retention on specific filing steps.",
    whyWorkedOrFailed:
      "Respondents' skepticism was rooted in one specific past experience, not a general lack of legal knowledge — addressing that experience directly is what shifted confidence, not legal content on its own.",
    conditions: "Training needs to explicitly name and address the specific past experience skepticism is rooted in.",
    cautions:
      "A general \"the system works\" message will not overcome distrust rooted in a specific bad experience — it has to be addressed by name.",
    wouldDoDifferently: "Include mock DLSA desk visits during orientation.",
    keyTakeaway:
      "Confidence gains come from directly addressing the specific reason people distrust the system, not from general legal education alone.",
    tldr: "Nali-Kali interactive modules directly addressing police hesitation significantly raised community trust.",
    imageUrl: "/case-images/local-language-training.webp",
    tags: ["PLV", "Haveri", "training design", "trust-building"],
    sectors: ["Legal Aid Training"],
    targetGroups: ["Women", "Frontline Community Workers"],
    geography: "Haveri district, Karnataka",
    createdAt: "2026-08-19T13:20:00.000Z",
    usefulCount: 31,
    commentCount: 8,
    organization: MOCK_ORGANIZATIONS.haveri,
  },
  {
    id: "f146ee41-6985-5759-b675-2d8303fa671c",
    isAnonymous: false,
    title: "Long-Tenured PLVs Want Validation, New PLVs Want Courage",
    problem: "The same training is given to both brand-new and multi-year PLVs, despite them needing different things from it.",
    context:
      "Composite survey of 10 respondents in Chikkaballapur: law students, long-tenured Anganwadi workers (some with decades of community work), a transgender-rights NGO worker, and general social workers, several with 5–10 years of PLV tenure.",
    approach: "Compared how long-tenured versus newer PLVs described what the training actually gave them.",
    evidenceOutcome:
      "Long-tenured respondents described the training as validating and formalising work they already did; newer respondents described a marked increase in courage to question authority and support people through the legal process.",
    whatWorked:
      "For long-tenured PLVs, training that formalises existing informal practice; for new PLVs, training that explicitly builds courage to engage authority.",
    whatFailed:
      "Several long-tenured PLVs described facing initial community resistance when first nominated for the role — something current training doesn't address at all.",
    whyWorkedOrFailed:
      "The same content serves two different psychological needs depending on tenure — validation versus courage-building — and isn't currently tailored to either.",
    conditions: "Segmenting training tracks or follow-up content by tenure could serve both groups better than one shared format.",
    cautions:
      "Don't assume experience means less support is needed — long-tenured PLVs still face community resistance that newer, formally-badged PLVs may not.",
    wouldDoDifferently:
      "Add a track specifically addressing how experienced community workers navigate resistance when their informal work becomes an official, visible role.",
    keyTakeaway:
      "The same training can succeed for opposite reasons depending on who's in the room — tenure changes what \"success\" even means for a participant.",
    tldr: "Tenured volunteers require recognition of their existing skills, whereas newcomers need courage-building.",
    imageUrl: "/case-images/plv-tenure-workshop.webp",
    tags: ["PLV", "Chikkaballapur", "training design", "PLV tenure"],
    sectors: ["Legal Aid Training"],
    targetGroups: ["Frontline Community Workers", "Transgender Community"],
    geography: "Chikkaballapur district, Karnataka",
    createdAt: "2026-08-20T16:00:00.000Z",
    usefulCount: 20,
    commentCount: 8,
    organization: MOCK_ORGANIZATIONS.chikkaballapur,
  },
  {
    id: "54e2479e-4a57-51ff-851c-1f43b5fd546c",
    isAnonymous: false,
    title: "Cybercrime Awareness Is Missing From Standard PLV Training",
    problem:
      "PLVs report handling cybercrime and workplace harassment (POSH) cases despite these areas being rarely covered in standard legal-aid training.",
    context:
      "Composite survey of 5 respondents in Kolar: long-tenured community/NGO-affiliated PLVs, a civic-organisation representative, and PLVs working specifically with the transgender community.",
    approach: "Compared respondents' self-reported case exposure against what the standard training curriculum actually covers.",
    evidenceOutcome:
      "Respondents specifically flagged POCSO and cybercrime awareness as rarely covered in standard trainings despite encountering it in practice; transgender respondents raised employment discrimination and demeaning (verbal) treatment by police as recurring, unaddressed issues.",
    whatWorked:
      "Training that was unusually substantive and engaging compared to prior sessions — particularly validating for transgender respondents.",
    whatFailed: "Standard curricula still under-cover cybercrime and don't address non-physical mistreatment PLVs face from authorities themselves.",
    whyWorkedOrFailed: "Curriculum design reflects historical common-case patterns rather than the case exposure PLVs currently report in the field.",
    conditions: "Curriculum review needs an ongoing feedback loop from PLVs' actual case exposure, not a fixed syllabus revisited occasionally.",
    cautions:
      "PLVs who themselves face discrimination (e.g. transgender PLVs) may encounter barriers from the very authorities they're meant to liaise with — that's a distinct support need, not just a training gap.",
    wouldDoDifferently:
      "Add cybercrime and POSH modules, and build an explicit protocol for PLVs experiencing mistreatment from police or administration themselves.",
    keyTakeaway: "Training content should track what PLVs are actually encountering in the field, not what the programme assumed at design time.",
    tldr: "Frontline volunteers increasingly confront digital fraud and cyber harassment without formal training.",
    imageUrl: "/case-images/cybercrime-training.webp",
    tags: ["PLV", "Kolar", "cybercrime", "training gaps"],
    sectors: ["Legal Aid Training", "Access to Justice"],
    targetGroups: ["Transgender Community", "Frontline Community Workers"],
    geography: "Kolar district, Karnataka",
    createdAt: "2026-08-21T08:30:00.000Z",
    usefulCount: 29,
    commentCount: 8,
    organization: MOCK_ORGANIZATIONS.kolar,
  },
];

export const MOCK_PEER_REVIEWS: Record<string, PeerReview[]> = {
  "2aea9e01-a1b2-5492-b230-5301fc13308c": [
    {
      id: "rev-1",
      strength: "Rigorous diagnosis of the structural bottleneck rather than placing blame on frontline workers.",
      concern: "Does not yet specify how DLSAs will coordinate with the Women & Child Development department.",
      missingContext: "State-level MOU guidelines between legal services authorities and healthcare/ASHA unions.",
      risk: "Risk of PLV burnout if dual-reporting persists without a dedicated ombudsperson.",
      recommendation: "Create a formal single-window DLSA reporting portal with dedicated duty time credit.",
      createdAt: "2026-08-16T14:00:00.000Z",
      reviewerName: "Adv. Rajeshwari Rao (Legal Aid Panelist)",
    },
  ],
  "54e2479e-4a57-51ff-851c-1f43b5fd546c": [
    {
      id: "rev-2",
      strength: "Accurately identifies emerging online financial fraud and harassment targeting vulnerable populations.",
      concern: "Paralegals need specific legal training on Section 66D IT Act and 1930 Helpline workflows.",
      missingContext: "Turnaround times for police cyber cells in rural districts.",
      risk: "Volunteers giving informal advice on frozen bank accounts without formal banking liaisons.",
      recommendation: "Pair every PLV cluster with an empanelled cyber-law advocate for instant case triage.",
      createdAt: "2026-08-22T10:30:00.000Z",
      reviewerName: "Sanjay Deshmukh (Digital Rights Fellow)",
    },
  ],
};

export const MOCK_PENDING_MODERATION: ModerationPost[] = [
  {
    id: "3375ad11-226e-536b-8c31-fab4b4b242ca",
    title: "Confusion Regarding Funds: What Districts Don't Track",
    problem: "Stipend structures vary widely by district, and many DLSAs don't have a clear process for budgeting PLV compensation at all.",
    keyTakeaway: "Compensation confusion doesn't just cause frustration — it can quietly steer PLVs toward easier cases.",
    status: "pending",
    createdAt: "2026-08-17T14:45:00.000Z",
    organizationName: "Karnataka State Legal Services Authority (KSLSA)",
  },
  {
    id: "0227ab25-e9da-5f40-8189-8976126c24cc",
    title: "A Shared Repository Was the Ecosystem's Own Idea",
    problem: "Valuable programme learnings from legal-aid interventions typically stay locked inside the organisation that generated them.",
    keyTakeaway: "The demand for a shared repository didn't come from a platform team — it came directly from frontline reviewers.",
    status: "pending",
    createdAt: "2026-08-18T10:00:00.000Z",
    organizationName: "Karnataka State Legal Services Authority (KSLSA)",
  },
  {
    id: "f146ee41-6985-5759-b675-2d8303fa671c",
    title: "Long-Tenured PLVs Want Validation, New PLVs Want Courage",
    problem: "The same training is given to both brand-new and multi-year PLVs, despite them needing different things from it.",
    keyTakeaway: "The same training can succeed for opposite reasons depending on who's in the room.",
    status: "pending",
    createdAt: "2026-08-20T16:00:00.000Z",
    organizationName: "Chikkaballapur DLSA",
  },
];

export const MOCK_INGESTION_ROWS: IngestionRow[] = [
  {
    id: "sub-101",
    organizationName: "Haveri DLSA",
    originalFilename: "haveri_plv_field_interviews_aug2026.docx",
    sourceType: "docx",
    redactionStatus: "needs_manual_review",
    redactedText:
      "[REDACTED_NAME_1], an Anganwadi teacher in [REDACTED_LOCATION_1] taluk, described assisting 14 domestic dispute victims. Police station [REDACTED_LOCATION_2] initially hesitated until DLSA panelist intervened.",
    redactionError: null,
    createdAt: "2026-08-22T08:15:00.000Z",
    report: {
      findings: [
        { category: "direct_identifier", count: 4 },
        { category: "quasi_identifier", count: 7 },
        { category: "location", count: 3 },
      ],
      residual_risk: "low",
      chunk_count: 2,
    },
  },
  {
    id: "sub-102",
    organizationName: "Kolar DLSA",
    originalFilename: "transgender_community_legal_aid_audit.pdf",
    sourceType: "pdf",
    redactionStatus: "needs_manual_review",
    redactedText:
      "Survey of 5 respondents in [REDACTED_LOCATION]. Flagged POCSO and cyber blackmail cases. Demeaning verbal treatment by local authorities was noted in 3 instances.",
    redactionError: null,
    createdAt: "2026-08-22T14:40:00.000Z",
    report: {
      findings: [
        { category: "direct_identifier", count: 2 },
        { category: "quasi_identifier", count: 5 },
      ],
      residual_risk: "low",
      chunk_count: 1,
    },
  },
];

export const MOCK_VERIFICATION_REQUESTS: VerificationRequestRow[] = [
  {
    id: "verif-ramanagara",
    profileId: "usr-ramanagara",
    requestType: "organization",
    displayName: "Ramanagara DLSA Coordinator",
    payload: {
      org_name: "Ramanagara DLSA",
      description: "District Legal Services Authority, Ramanagara district, Karnataka.",
      sectors: ["Access to Justice"],
      jurisdiction: "Ramanagara District",
    },
    createdAt: "2026-08-23T06:00:00.000Z",
  },
];

export const MOCK_KNOWLEDGE_GAPS = [
  { sector: "Prisoner Rights & Bail", insight_count: 0 },
  { sector: "Labour & Migrant Rights", insight_count: 0 },
  { sector: "Disability Justice", insight_count: 0 },
  { sector: "Funding & Compensation", insight_count: 1 },
  { sector: "Policy", insight_count: 2 },
  { sector: "Access to Justice", insight_count: 5 },
  { sector: "Legal Aid Training", insight_count: 6 },
];

export const MOCK_SEARCH_LOGS = [
  { query: "paralegal volunteer burnout ASHA", created_at: "2026-08-23T08:00:00.000Z" },
  { query: "cybercrime complaint training for PLVs", created_at: "2026-08-23T07:45:00.000Z" },
  { query: "DLSA stipend tracking Karnataka", created_at: "2026-08-23T06:30:00.000Z" },
  { query: "domestic violence police non-response", created_at: "2026-08-23T05:15:00.000Z" },
  { query: "transgender legal aid discrimination", created_at: "2026-08-23T04:20:00.000Z" },
];

export const MOCK_REPORTS = [
  {
    id: "rep-1",
    target_kind: "comment",
    target_id: "2aea9e01-a1b2-5492-b230-5301fc13308c-demo-2",
    reason: "Contains specific courthouse personnel name in subtext",
    description: "Please check if the mention requires further anonymization.",
    status: "open",
    created_at: "2026-08-22T16:20:00.000Z",
  },
];
