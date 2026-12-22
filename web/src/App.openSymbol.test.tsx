// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { api } from "./api";
import { setLocale } from "./i18n";
import { App } from "./App";

// A schematic's instance names its symbol by a reference: a cell's is its folder path, lib/cell/cell.sym (cellpath.ts).
const state = vi.hoisted(() => ({ mounts: {} as Record<string, number>, ref: "" }));
type EditorProps = { readonly: boolean; lib: string; cell: string; onOpenSymbol?: (symbol: string) => void };
vi.mock("./editors/SchematicView", async () => {
  const { useEffect } = await import("react");
  return { SchematicView: ({ lib, cell, readonly, onOpenSymbol }: EditorProps) => {
    const key = `${lib}/${cell}/schematic`;
    useEffect(() => { state.mounts[key] = (state.mounts[key] ?? 0) + 1; }, []);
    return <button data-readonly={readonly} data-testid={key} onClick={() => onOpenSymbol?.(state.ref)}>open</button>;
  } };
});
vi.mock("./editors/SymbolEditor", async () => {
  const { useEffect } = await import("react");
  return { SymbolEditor: ({ lib, cell }: EditorProps) => {
    const key = `${lib}/${cell}/symbol`;
    useEffect(() => { state.mounts[key] = (state.mounts[key] ?? 0) + 1; }, []);
    return null;
  } };
});
vi.mock("./layout", () => ({ Splitter: () => null, RowSplitter: () => null, TabStrip: ({ children }: { children: React.ReactNode }) => children }));
vi.mock("./editors/LayoutEditor", () => ({ LayoutEditor: ({ readonly, cell, onOpenCell }: EditorProps & { onOpenCell: (cell: string) => void }) => (
  <button data-testid={cell + "-layout"} data-readonly={readonly} onClick={() => onOpenCell("amp")}>child</button>
) }));
vi.mock("./panels/ChatPanel", () => ({ ChatPanel: () => null }));
vi.mock("./panels/ChangesPanel", () => ({ ChangesPanel: () => null }));
vi.mock("./panels/SymbolCheckPanel", () => ({ SymbolCheckPanel: () => null }));
vi.mock("./api", async (original) => ({ ...await original<typeof import("./api")>(), api: {
  projects: vi.fn(async () => [{ name: "p", pdk: null, pdk_requested: null }]),
  pdks: vi.fn(async () => []),
  project: vi.fn(async () => ({ name: "p", pdk: null, pdk_requested: null, libraries: [
    { name: "l", readonly: false, origin: "project", has_layout: false }, { name: "ip", readonly: true, origin: "project", has_layout: false },
  ] })),
  cells: vi.fn(async (_p: string, lib: string) => lib === "ip"
    ? [{ name: "amp", views: ["symbol", "schematic"], top: false }, { name: "a b", views: ["symbol"], top: false }]
    : [{ name: "top", views: ["schematic", "layout"], top: true }, { name: "amp", views: ["symbol", "schematic"], top: false }]),
  changesets: vi.fn(async () => []), live: vi.fn(async () => []),
  deps: vi.fn(async () => ({ format: 1, libraries: [], tools: [], issues: [], warnings: [], notes: [], ok: true,
    pdk: { requested: null, locked: null, commit: null, installed: null, state: "none", changed: [], verified_by: null, ok: true } })),
  gitStatus: vi.fn(async () => ({ repo: false, setup: null, prefix: null, branch: null, head: null, operation: null, conflicted: [], cells: [], other: [], unsaved: [] })),
} }));

beforeEach(async () => {
  vi.clearAllMocks();
  state.mounts = {};
  location.hash = "#/p/p?chat=0";
  const tabs = [{ id: "l/top/schematic", lib: "l", cell: "top", view: "schematic" }];
  const storage = new Map([["undine.tabs.p", JSON.stringify({ tabs, active: "l/top/schematic" })]]);
  vi.stubGlobal("localStorage", { getItem: (key: string) => storage.get(key) ?? null, setItem: (key: string, value: string) => storage.set(key, value) });
  await setLocale("en");
});
afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

const openRef = async (ref: string) => {
  render(<App />); await act(async () => {});
  state.ref = ref;
  await act(async () => fireEvent.click(screen.getByTestId("l/top/schematic")));
  await act(async () => {});
};

it("opens the cell of a library-qualified folder reference in that library", async () => {
  await openRef("ip/amp/amp.sym");
  expect(state.mounts["ip/amp/schematic"]).toBe(1);
  expect(state.mounts["l/amp/schematic"]).toBeUndefined();
});

it("opens a %-encoded cell folder by its cell name", async () => {
  await openRef("ip/a%20b/a%20b.sym");
  expect(state.mounts["ip/a b/symbol"]).toBe(1);
});

it("looks a folder reference relative to the placing library up there first", async () => {
  await openRef("amp/amp.sym");
  expect(state.mounts["l/amp/schematic"]).toBe(1);
  expect(state.mounts["ip/amp/schematic"]).toBeUndefined();
});

it("does not read lib/cell/cell.sym as the flat lib/cell.sym of a library named after the cell", async () => {
  await openRef("nolib/amp/amp.sym");                              // a library the project does not have
  expect(state.mounts["l/amp/schematic"]).toBeUndefined();
  expect(state.mounts["ip/amp/schematic"]).toBeUndefined();
  expect(api.cells).not.toHaveBeenCalledWith("p", "amp");
});

it("opens an existing schematic for inspection without remounting and descends read-only", async () => {
  render(<App />);
  await act(async () => {});
  const top = screen.getByTestId("l/top/schematic");
  fireEvent.click(document.querySelector(".cellrow .inspect")!);
  expect(top.dataset.readonly).toBe("true");
  expect(state.mounts["l/top/schematic"]).toBe(1);
  state.ref = "amp/amp.sym";
  await act(async () => fireEvent.click(top));
  const child = screen.getByTestId("l/amp/schematic");
  expect(child.dataset.readonly).toBe("true");
  fireEvent.click(screen.getByText("Enable editing"));
  expect(child.dataset.readonly).toBe("false");
  expect(top.dataset.readonly).toBe("true");
  expect(localStorage.getItem("undine.tabs.p")).not.toContain("inspect");
});

it("remembers protection for one view only and lets the user explicitly remove it", async () => {
  const app = render(<App />);
  await act(async () => {});
  fireEvent.click(screen.getByText("Protect view"));
  app.unmount();
  render(<App />);
  await act(async () => {});
  const top = screen.getByTestId("l/top/schematic");
  expect(top.dataset.readonly).toBe("true");
  fireEvent.click(document.querySelector(".cellrow .v-layout")!);
  const layout = screen.getByTestId("top-layout");
  expect(layout.dataset.readonly).toBe("false");
  fireEvent.click(screen.getByText("Read-only"));
  fireEvent.click(layout);
  expect(screen.getByTestId("amp-layout").dataset.readonly).toBe("true");
  fireEvent.click(document.querySelector(".cellrow .v-schematic")!);
  fireEvent.click(screen.getByText("Remove protection"));
  expect(top.dataset.readonly).toBe("false");
  expect(localStorage.getItem("undine.protectedViews.p")).toBe("[]");
});

it("never offers editing or protection controls for a dependency", async () => {
  await openRef("ip/amp/amp.sym");
  expect(screen.getByTestId("ip/amp/schematic").dataset.readonly).toBe("true");
  expect(screen.queryByText("Enable editing")).toBeNull();
  expect(screen.queryByText("Protect view")).toBeNull();
});

it("keeps another tab's protections and responds to storage changes for this project", async () => {
  render(<App />);
  await act(async () => {});
  const key = "undine.protectedViews.p";
  localStorage.setItem(key, '["l/amp/layout"]');
  fireEvent.click(screen.getByText("Protect view"));
  expect(JSON.parse(localStorage.getItem(key)!)).toEqual(["l/amp/layout", "l/top/schematic"]);
  localStorage.setItem(key, "[]");
  act(() => { window.dispatchEvent(new StorageEvent("storage", { key })); });
  expect(screen.getByTestId("l/top/schematic").dataset.readonly).toBe("false");
});

it("keeps temporary inspection active if the browser refuses to save protection", async () => {
  render(<App />);
  await act(async () => {});
  fireEvent.click(screen.getByText("Read-only"));
  vi.stubGlobal("localStorage", { getItem: () => null, setItem: () => { throw new Error("quota"); } });
  fireEvent.click(screen.getByText("Protect view"));
  expect(screen.getByTestId("l/top/schematic").dataset.readonly).toBe("true");
  expect(screen.getByText("Could not save view protection in this browser.")).toBeTruthy();
});

it("repairs malformed storage on the next explicit choice", async () => {
  localStorage.setItem("undine.protectedViews.p", "{");
  render(<App />);
  await act(async () => {});
  fireEvent.click(screen.getByText("Protect view"));
  expect(localStorage.getItem("undine.protectedViews.p")).toBe('["l/top/schematic"]');
});

it.each(["cs1", "base"])("shares protection with %s without overriding baseline permissions", async (suffix) => {
  location.hash = `#/p/p~${suffix}/o/l/top/schematic?chat=0`;
  localStorage.setItem("undine.protectedViews.p", '["l/top/schematic"]');
  render(<App />);
  await act(async () => {});
  expect(screen.getByTestId("l/top/schematic").dataset.readonly).toBe("true");
  if (suffix === "base") expect(screen.queryByText("Remove protection")).toBeNull();
  else expect(screen.getByText("Remove protection")).toBeTruthy();
});

it.each(["schematic", "layout"])("releases a child %s when preview writing ends", async view => {
  vi.useFakeTimers();
  try {
    location.hash = `#/p/p~cs1/o/l/top/${view}?chat=0`;
    vi.mocked(api.live).mockResolvedValueOnce([{ id: "cs1", title: "edit", writer: {
      kind: "mcp", owner: "agent", label: null, since: "2026-01-01T00:00:00Z", stop_requested: false,
    } }]);
    render(<App />);
    await act(async () => {});
    const editor = (cell: string) => screen.getByTestId(view === "layout" ? cell + "-layout" : `l/${cell}/schematic`);
    expect(editor("top").dataset.readonly).toBe("true");
    state.ref = "amp/amp.sym";
    await act(async () => fireEvent.click(editor("top")));
    expect(editor("amp").dataset.readonly).toBe("true");
    await act(async () => { await vi.advanceTimersByTimeAsync(3000); });
    expect(editor("top").dataset.readonly).toBe("false");
    expect(editor("amp").dataset.readonly).toBe("false");
  } finally { vi.useRealTimers(); }
});
