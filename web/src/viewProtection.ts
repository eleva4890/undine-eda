import { useEffect, useMemo, useState } from "react";

function readViews(key: string): Set<string> {
  const raw = localStorage.getItem(key);
  let ids: unknown;
  try { ids = JSON.parse(raw ?? "[]"); }
  catch { return new Set(); } // A later explicit choice repairs malformed JSON.
  return new Set(Array.isArray(ids) ? ids.filter(id => typeof id === "string") : []);
}

// A browser preference, independent of project files and backend permissions.
export function useViewProtection(project: string | null) {
  const key = `undine.protectedViews.${project}`;
  const [revision, refresh] = useState(0);
  const protectedViews = useMemo(() => {
    try { return readViews(key); }
    catch { return new Set<string>(); } // Temporary inspection still works without storage.
  }, [key, revision]);

  useEffect(() => {
    const changed = (event: StorageEvent) => {
      if (event.key === key || event.key === null) refresh(n => n + 1);
    };
    window.addEventListener("storage", changed);
    return () => window.removeEventListener("storage", changed);
  }, [key]);

  function toggleProtection(id: string) {
    // Keep settings for other views saved by another tab since our last render.
    const next = readViews(key);
    if (protectedViews.has(id)) next.delete(id);
    else next.add(id);
    localStorage.setItem(key, JSON.stringify([...next]));
    refresh(n => n + 1);
  }
  return { protectedViews, toggleProtection };
}
