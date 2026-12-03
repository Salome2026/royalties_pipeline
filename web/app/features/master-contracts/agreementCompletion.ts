import { agreementAllocation, repartition, type Allocation, type MasterAgreement } from "./contractLogic";
import { agreementHeading } from "./agreementPresentation";

// Describe the existing closing requirements without treating an incomplete share as a missing date.
export function agreementCompletionIssues(agreements: MasterAgreement[], fallback: Allocation): string[] {
  return agreements.flatMap((agreement, index) => {
    const label = agreementHeading(agreement, index, agreements.length);
    const issues: string[] = [];
    if (!agreement.effective_from && !agreement.effective_from_history)
      issues.push(`${label}: falta definir desde cuándo rige el acuerdo.`);
    const allocation = agreementAllocation(agreement, fallback);
    if (!repartition(agreement, allocation)) {
      const pending = [{ artist: allocation.principal, percent: allocation.principal_percent }, ...allocation.participants]
        .filter(row => row.percent == null && row.artist.trim()).map(row => row.artist);
      issues.push(pending.length ? `${label}: falta completar ${pending.length === 1 ? "el porcentaje" : "los porcentajes"} de ${pending.join(", ")}.`
        : `${label}: falta completar los datos del reparto.`);
    }
    return issues;
  });
}
