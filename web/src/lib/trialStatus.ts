// The status chip on a repurposing hypothesis. "inTrials" is an exact match: the drug has a clinical-indication
// record for that very disease term in the sources the graph reads. Its absence is not "untested": trial
// registries are not part of the public build, and a record may sit on a broader or narrower disease term.
export type TrialStatus = "trials" | "approved_related" | "related_trials" | "no_record";

export function trialStatus(inTrials: boolean, approvedInLineage?: boolean | null, trialsInLineage?: boolean | null): TrialStatus {
  return inTrials ? "trials" : approvedInLineage ? "approved_related" : trialsInLineage ? "related_trials" : "no_record";
}

export const TRIAL_LABEL: Record<TrialStatus, string> = {
  trials: "in clinical trials",
  approved_related: "approved for a related disease",
  related_trials: "in trials for a related disease",
  no_record: "no trial record here",
};

export const TRIAL_NOTE: Record<TrialStatus, string> = {
  trials: "The drug has a clinical-indication record for this disease. A trial is not a result.",
  approved_related: "The drug is approved for a broader or narrower form of this disease.",
  related_trials: "No record for this exact disease term, but the drug has a clinical-indication record for a broader or narrower form of it. A trial is not a result.",
  no_record: "No clinical-indication record for this pair in the sources this graph reads. That is not the same as untested: trials may exist that these sources do not list.",
};
