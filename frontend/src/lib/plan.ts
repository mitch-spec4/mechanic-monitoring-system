import { mark } from "../i18n";
import type { User } from "../services/api";
import type { Feature } from "../services/types";

// What each feature is called, and the first plan that includes it (as backend/app/services/plans.py).
export const FEATURES: Record<Feature, { name: string; plan: string }> = {
  insights: { name: mark("Insights and exports"), plan: "Professional" },
  maintenance: { name: mark("Planned maintenance and reminders"), plan: "Professional" },
  routes: { name: mark("Route planning"), plan: "Business" },
  costing: { name: mark("Job costing and margins"), plan: "Business" },
  forms: { name: mark("Custom forms and certificates"), plan: "Professional" },
  crews: { name: mark("Crew jobs"), plan: "Professional" },
  reliability: { name: mark("Downtime and reliability reports"), plan: "Business" },
  scheduling: { name: mark("Smart scheduling and skills"), plan: "Professional" },
  automations: { name: mark("Workflow automations"), plan: "Business" },
  custom_fields: { name: mark("Custom fields and statuses"), plan: "Business" },
  branches: { name: mark("Multiple branches"), plan: "Business" },
  sms: { name: mark("Text message reminders"), plan: "Professional" },
  api: { name: mark("Calendar feeds, API and webhooks"), plan: "Business" },
};

/** Whether the company's plan includes a feature. A profile saved before plans had features says
 *  yes: the server checks anyway, and the next sign-in brings the list. */
export function can(user: User | null | undefined, feature: Feature) {
  return !user?.features || user.features.includes(feature);
}
