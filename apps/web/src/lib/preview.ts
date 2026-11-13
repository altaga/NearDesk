import { authedFetch } from "./api";

const MAX_ASSET_BYTES = 1_500_000;
const MAX_ASSETS = 12;

async function fetchPart(port: number, path: string): Promise<Response | null> {
  try {
    const res = await authedFetch(`/v1/edge/preview/${port}/${path.replace(/^\//, "")}`, { cache: "no-store" });
    return res.ok ? res : null;
  } catch {
    return null;
  }
}

const isLocalPath = (ref: string | null): ref is string => !!ref && !/^([a-z][a-z0-9+.-]*:|\/\/|#|data:)/i.test(ref);

const toDataUrl = (buf: ArrayBuffer, mime: string) => {
  let bin = "";
  const bytes = new Uint8Array(buf);
  for (let i = 0; i < bytes.length; i += 0x8000) bin += String.fromCharCode.apply(null, Array.from(bytes.subarray(i, i + 0x8000)));
  return `data:${mime};base64,${btoa(bin)}`;
};

/**
 * A self-contained copy of a page served by one of the board's jobs: the HTML plus its stylesheets, scripts and
 * images, all fetched through the relay and inlined. It is shown in a sandboxed iframe (no access to the desk).
 * Pages that load code or data at run time from the board (API calls, bundlers fetching chunks) will not work
 * fully: this is a preview, not a tunnel.
 */
export async function buildPreviewHtml(port: number, path = ""): Promise<{ html: string; note: string } | { error: string }> {
  const page = await fetchPart(port, path);
  if (!page) return { error: "The service did not return a page (is it running and serving on that port?)." };
  const doc = new DOMParser().parseFromString(await page.text(), "text/html");
  let inlined = 0;
  let skipped = 0;
  const base = path.includes("/") ? path.slice(0, path.lastIndexOf("/") + 1) : "";

  for (const link of Array.from(doc.querySelectorAll('link[rel="stylesheet"]'))) {
    const href = link.getAttribute("href");
    if (!isLocalPath(href)) continue;
    if (inlined >= MAX_ASSETS) {
      skipped++;
      continue;
    }
    const res = await fetchPart(port, base + href);
    if (!res) {
      skipped++;
      continue;
    }
    const style = doc.createElement("style");
    style.textContent = (await res.text()).slice(0, MAX_ASSET_BYTES);
    link.replaceWith(style);
    inlined++;
  }
  for (const script of Array.from(doc.querySelectorAll("script[src]"))) {
    const src = script.getAttribute("src");
    if (!isLocalPath(src)) continue;
    if (inlined >= MAX_ASSETS) {
      skipped++;
      continue;
    }
    const res = await fetchPart(port, base + src);
    if (!res) {
      skipped++;
      continue;
    }
    const inline = doc.createElement("script");
    inline.textContent = (await res.text()).slice(0, MAX_ASSET_BYTES).replace(/<\/script/gi, "<\\/script");
    script.replaceWith(inline);
    inlined++;
  }
  for (const img of Array.from(doc.querySelectorAll("img[src]"))) {
    const src = img.getAttribute("src");
    if (!isLocalPath(src)) continue;
    if (inlined >= MAX_ASSETS) {
      skipped++;
      continue;
    }
    const res = await fetchPart(port, base + src);
    if (!res) {
      skipped++;
      continue;
    }
    const buf = await res.arrayBuffer();
    if (buf.byteLength > MAX_ASSET_BYTES) {
      skipped++;
      continue;
    }
    img.setAttribute("src", toDataUrl(buf, res.headers.get("content-type") || "image/png"));
    inlined++;
  }
  return {
    html: "<!doctype html>" + doc.documentElement.outerHTML,
    note: `${inlined} asset${inlined === 1 ? "" : "s"} inlined${skipped ? `, ${skipped} could not be loaded` : ""}`,
  };
}
