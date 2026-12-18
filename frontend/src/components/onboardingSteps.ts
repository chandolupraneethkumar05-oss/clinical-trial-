export type OnboardingView = 'landing' | 'patient' | 'studio' | 'admin';

export interface OnboardingStep {
  id: string;
  targetId: string;
  title: string;
  what: string;
  why: string;
  how: string;
}

export const VIEW_WELCOME_META: Record<
  OnboardingView,
  { badge: string; heading: string; description: string }
> = {
  landing: {
    badge: 'Interactive Guided Tour',
    heading: 'Welcome to ProtocolShield',
    description:
      'ProtocolShield stress-tests clinical trial protocols against 10,000 synthetic patient records, calculates Patient Burden Index (PBI), and reveals recruitment bottlenecks before site activation.',
  },
  studio: {
    badge: 'Investigator Studio Tour',
    heading: 'Welcome to the Feasibility Studio',
    description:
      'Parse clinical protocol PDFs, test eligibility threshold changes in real time against DuckDB, and review FDA-aligned amendment proposals with full audit logging.',
  },
  patient: {
    badge: 'Patient Screening Tour',
    heading: 'Welcome to the Patient Portal',
    description:
      'Evaluate preliminary clinical trial matches safely using your health parameters while preserving clinical provenance and investigator review guardrails.',
  },
  admin: {
    badge: 'Governance Console Tour',
    heading: 'Welcome to System Administration',
    description:
      'Monitor DuckDB readiness, manage clinician role promotions, review pending patient screenings, and verify tamper-evident SHA-256 audit chains.',
  },
};

export const PORTAL_STEPS: Record<OnboardingView, OnboardingStep[]> = {
  landing: [
    {
      id: 'landing-hero-launch',
      targetId: 'landing-hero-launch',
      title: 'Launch Feasibility Studio',
      what: 'Opens the interactive clinical trial feasibility studio or patient screening workspace.',
      why: 'Lets sponsors, investigators, and patients move from overview metrics into live protocol analysis.',
      how: 'Click "Launch Feasibility Studio" (or "Launch Studio" in the top bar) to sign in and begin.',
    },
    {
      id: 'landing-paradox',
      targetId: 'landing-paradox',
      title: 'Trial Attrition Drivers',
      what: 'Displays live DuckDB cohort benchmarks on screen failure rates, travel distance, and visit burden.',
      why: 'Quickly reveals whether exclusion gates or clinic visit length create the biggest recruitment friction.',
      how: 'Review each card to compare baseline NSCLC screen failures and the Tufts CSDD PBI score.',
    },
    {
      id: 'landing-scenarios',
      targetId: 'landing-scenarios',
      title: 'Interactive Retention Simulator',
      what: 'Compares 52-week retention trajectories across Baseline, Relaxed eGFR, and Decentralized Visit plans.',
      why: 'Shows how targeted protocol amendments recover eligible candidates and reduce dropout.',
      how: 'Click any of the three scenario cards to switch the live Kaplan-Meier retention chart.',
    },
    {
      id: 'landing-clause-preview',
      targetId: 'landing-clause-preview',
      title: 'Protocol Clause Diagnostics',
      what: 'Highlights restrictive inclusion and exclusion clauses alongside DuckDB patient recovery counts.',
      why: 'Pinpoints exact eligibility criteria (such as eGFR, ECOG, or biopsy) that limit enrollment.',
      how: 'Click any highlighted clause chip inside the preview document to inspect its projected impact.',
    },
    {
      id: 'landing-soa-slider',
      targetId: 'landing-soa-slider',
      title: 'Telehealth & Burden Matrix',
      what: 'Models migrating in-clinic visits to virtual telehealth using Tufts CSDD dwell weights.',
      why: 'Demonstrates how decentralized assessments reduce clinic fatigue without weakening study rigor.',
      how: 'Drag the Telehealth Migration slider from 0% to 60% to preview total clinic hours saved.',
    },
    {
      id: 'landing-auth-menu',
      targetId: 'landing-auth-menu',
      title: 'Sign In & Tour Controls',
      what: 'Provides role-based authentication and quick access to your profile and guided tour.',
      why: 'Unlocks full PDF protocol parsing, patient screening, and administrator governance.',
      how: 'Click "Sign In" to authenticate, or use "Take a Tour" in the header anytime to replay this guide.',
    },
  ],
  studio: [
    {
      id: 'studio-templates',
      targetId: 'studio-templates',
      title: 'Reference Protocol Templates',
      what: 'Switches between pre-calibrated Phase II/III oncology protocols (NSCLC, TNBC, and Myeloma).',
      why: 'Lets you benchmark different tumor indications and study complexity levels immediately.',
      how: 'Click any protocol button to reload its eligibility funnel, visit schedule, and burden score.',
    },
    {
      id: 'studio-upload',
      targetId: 'studio-upload',
      title: 'Upload Protocol PDF',
      what: 'Parses real clinical trial PDFs to extract Schedules of Assessments and structured eligibility rules.',
      why: 'Stress-tests your own draft protocol against the 10,000-patient synthetic cohort in seconds.',
      how: 'Drag and drop a protocol PDF here or click "Browse" to open the upload parser.',
    },
    {
      id: 'studio-tabs',
      targetId: 'studio-tabs',
      title: 'Studio Analytics Views',
      what: 'Navigates between Sensitivity Sandbox, Schedule of Assessments, Burden & Equity, Benchmarks, and Audit Trail.',
      why: 'Brings cohort modeling, visit burden heatmaps, peer trials, and audit logs into one workspace.',
      how: 'Click any tab in this ribbon to inspect its corresponding charts and tables.',
    },
    {
      id: 'studio-optimizer',
      targetId: 'studio-optimizer',
      title: 'AI Protocol Optimizer',
      what: 'Generates FDA-aligned eligibility and visit-schedule amendment proposals with redline diffs.',
      why: 'Surfaces data-backed protocol edits that boost enrollment yield and lower dropout risk.',
      how: 'Click "AI Optimizer" to review proposed amendments and apply changes in one click.',
    },
    {
      id: 'studio-export',
      targetId: 'studio-export',
      title: 'Export Feasibility Dossier',
      what: 'Creates a structured, print-ready feasibility summary report with your live simulation metrics.',
      why: 'Makes it easy to share stress-test findings and amendment rationale with review boards.',
      how: 'Click "Export" to preview or print the dossier for your study team.',
    },
    {
      id: 'ai-agent',
      targetId: 'ai-agent-launcher',
      title: 'AI Clinical Assistant',
      what: 'Opens the context-aware ProtocolShield assistant supporting text and voice interaction.',
      why: 'Answers questions about clinical criteria, DuckDB metrics, and burden scores without leaving your task.',
      how: 'Click this avatar launcher whenever you want guided help or quick protocol explanations.',
    },
  ],
  patient: [
    {
      id: 'patient-demo-btn',
      targetId: 'patient-demo-btn',
      title: 'Sample Patient Profile',
      what: 'Fills the form with a realistic synthetic demonstration patient profile.',
      why: 'Lets you preview how trial matching and provenance checks work before entering personal details.',
      how: 'Click "Load Demo Patient Profile" to auto-fill sample labs, or click again to clear.',
    },
    {
      id: 'patient-form',
      targetId: 'patient-form',
      title: 'Clinical Parameters Form',
      what: 'Captures age, cancer stage, ECOG performance status, lab metrics, and travel distance.',
      why: 'Matches your profile accurately while keeping unprovided optional labs flagged for clinician review.',
      how: 'Enter the clinical values you know and leave unknown optional fields blank.',
    },
    {
      id: 'patient-screen-btn',
      targetId: 'patient-screen-btn',
      title: 'Run Eligibility Screening',
      what: 'Evaluates your clinical profile against active trial eligibility rules in real time.',
      why: 'Quickly identifies preliminary study matches, exclusion reasons, and estimated visit burden.',
      how: 'Click "Run Eligibility Screening" after completing your profile to view results.',
    },
    {
      id: 'patient-results',
      targetId: 'patient-results',
      title: 'Evaluated Trial Portfolio',
      what: 'Displays matched clinical trials, burden estimates, and investigator verification badges.',
      why: 'Clarifies which matches are preliminary and need licensed investigator confirmation.',
      how: 'Review each evaluated trial card on this panel once screening finishes.',
    },
    {
      id: 'ai-agent',
      targetId: 'ai-agent-launcher',
      title: 'AI Clinical Assistant',
      what: 'Explains lab metrics, clinical trial acronyms, and screening terminology in plain language.',
      why: 'Helps you understand eligibility requirements before speaking with a study team.',
      how: 'Click this avatar launcher anytime to ask questions by text or voice.',
    },
  ],
  admin: [
    {
      id: 'admin-tabs',
      targetId: 'admin-tabs',
      title: 'Governance Consoles',
      what: 'Switches between System & Cohort Ops, User Governance, Clinical Queue, and Audit Trail.',
      why: 'Centralizes role promotions, clinician verifications, and compliance monitoring.',
      how: 'Click any console tab to inspect or manage that administrative workflow.',
    },
    {
      id: 'admin-refresh-btn',
      targetId: 'admin-refresh-btn',
      title: 'Live System Refresh',
      what: 'Re-queries DuckDB readiness, cohort counts, and SHA-256 audit chain integrity.',
      why: 'Verifies live production database health and tamper-evident audit continuity on demand.',
      how: 'Click "Refresh Live Data" whenever you want a fresh snapshot of system status.',
    },
    {
      id: 'admin-studio-btn',
      targetId: 'admin-studio-btn',
      title: 'Doctor Feasibility Studio',
      what: 'Opens the full investigator studio workspace directly from the admin console.',
      why: 'Allows administrators to inspect or simulate study protocols without signing out.',
      how: 'Click "Doctor Studio" in the header to switch into the feasibility studio.',
    },
    {
      id: 'ai-agent',
      targetId: 'ai-agent-launcher',
      title: 'AI Operations Assistant',
      what: 'Provides rapid summaries of audit logs, system readiness, and protocol metrics.',
      why: 'Speeds up operational triage during platform governance checks.',
      how: 'Click this avatar launcher to chat with or speak to the assistant.',
    },
  ],
};
