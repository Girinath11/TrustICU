import { useEffect, useState } from "react";
import { api } from "./api";

/** What the live model predicts, so pages label the risk correctly. */
export interface RiskTarget {
  key: "24h" | "in_hospital";
  short: string; // column headers: "24 h risk"
  long: string; // panel titles: "24 h in-hospital mortality risk"
  sentence: string; // "dies in hospital within the next 24 hours"
}

const TARGETS: Record<RiskTarget["key"], RiskTarget> = {
  "24h": { key: "24h", short: "24 h risk", long: "24 h in-hospital mortality risk", sentence: "died in hospital within the next 24 hours" },
  in_hospital: { key: "in_hospital", short: "Mortality risk", long: "In-hospital mortality risk", sentence: "died later in the same hospital stay" },
};

let cached: Promise<RiskTarget> | null = null;

function load(): Promise<RiskTarget> {
  cached ??= api<{ target_key?: RiskTarget["key"] }>("/api/model")
    .then((m) => TARGETS[m.target_key ?? "24h"] ?? TARGETS["24h"])
    .catch(() => {
      cached = null;
      return TARGETS["24h"];
    });
  return cached;
}

export function useRiskTarget(): RiskTarget {
  const [t, setT] = useState<RiskTarget>(TARGETS["24h"]);
  useEffect(() => {
    load().then(setT);
  }, []);
  return t;
}
