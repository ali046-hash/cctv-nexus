import { useEffect, useState } from "react";
import api from "@/lib/api";

export function useLookups() {
  const [lookups, setLookups] = useState(null);
  useEffect(() => {
    api.get("/lookups").then((r) => setLookups(r.data)).catch(() => setLookups(null));
  }, []);
  return lookups;
}
