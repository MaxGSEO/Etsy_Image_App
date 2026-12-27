import {shopMode,shopClient} from "./shop.js";
export const steps = [
  "Photos",
  "Facts",
  "Gallery",
  "Listing",
  "Review",
  "Export",
];
export const currencies = ["USD", "EUR", "GBP", "CAD", "AUD", "THB"];
export const stages = steps.map((x) => x.toLowerCase());
export const lanes = ["in_progress", "needs_review", "ready_to_export"];
export const roles = {
  product: "Product",
  overhead: "Overhead",
  complete_set: "Complete set",
  setting: "Setting",
};
export async function connect() {
  const {createClient} = await import("@supabase/supabase-js");
  const { url, key } = await (await fetch("/api/config")).json();
  return createClient(url, key, {
    auth: {
      storageKey: "listing-studio-r1-session",
      detectSessionInUrl: false,
    },
  });
}
export function client(auth, w) {
  if (shopMode) return shopClient();
  return async (path, method = "GET", body, key = crypto.randomUUID()) => {
    const {
      data: { session },
    } = await auth.auth.getSession();
    if (!session) throw Error("Sign in again.");
    const headers = { Authorization: "Bearer " + session.access_token };
    if (method !== "GET") headers["Idempotency-Key"] = key;
    if (body && !(body instanceof FormData)) {
      headers["Content-Type"] = "application/json";
      body = JSON.stringify(body);
    }
    const url = path.startsWith("/api/") ? path : "/api/workspaces/" + w + path;
    const send = () => fetch(url, { method, body, headers });
    let res = await send();
    if (res.status === 401) {
      // A request can cross the access token's expiry while a draft is dirty.
      // Reuse its exact payload and key, and never replay across identities.
      const { data: current } = await auth.auth.getSession();
      if (current.session?.user.id !== session.user.id)
        throw Error("Session changed. Sign in again.");
      const refreshed = current.session.access_token === session.access_token
        ? await auth.auth.refreshSession()
        : { data: current };
      if (refreshed.error) throw Error("Unable to refresh session. Retry when connected.");
      const fresh = refreshed.data.session;
      if (fresh?.user.id !== session.user.id)
        throw Error("Session changed. Sign in again.");
      headers.Authorization = "Bearer " + fresh.access_token;
      res = await send();
      if (res.status === 401) {
        const { data } = await auth.auth.getSession();
        if (data.session?.access_token === fresh.access_token)
          await auth.auth.signOut({ scope: "local" });
        throw Error("Session expired. Sign in again.");
      }
    }
    if (!res.ok) {
      const data = await res.json().catch(() => ({}));
      const message =
        data.issues?.map((i) => [i.field, i.message].join(" ")).join(", ") ||
        data.code?.replaceAll("_", " ") ||
        "Please retry";
      throw Object.assign(Error(message), data, { status: res.status });
    }
    if (res.headers.get("content-type")?.includes("application/json"))
      return res.json();
    return res;
  };
}
export function editable(d) {
  const { name, sku, facts, sources, buyer_photos, fields, offer } = d;
  return {
    name,
    sku,
    facts,
    sources: sources.map(({ image_id, role }) => ({ image_id, role })),
    buyer_photos: buyer_photos.map(({ image_id, alt }) => ({ image_id, alt })),
    fields,
    offer,
  };
}


// Ordered image collections and tags are atomic. A seller must choose an
// entire order rather than combining unrelated positions from two versions.
export function localEdits(base, mine, latest) {
  const changes = [];
  function visit(before, local, remote, key) {
    if (local && typeof local === "object" && !Array.isArray(local)) {
      for (const k of Object.keys(local))
        visit(before[k], local[k], remote[k], key ? key + "." + k : k);
      return;
    }
    const value = JSON.stringify(local);
    if (key.startsWith("facts.approved_") || key === "facts.confirmed" || value === JSON.stringify(before) ||
        value === JSON.stringify(remote)) return;
    changes.push({ key, local, remote,
      collision: JSON.stringify(before) !== JSON.stringify(remote) });
  }
  visit(base, mine, latest, "");
  return changes;
}

export function reapply(latest, changes, selected) {
  const next = structuredClone(latest);
  for (const { key, local } of changes) {
    if (!selected.includes(key)) continue;
    const [group, field] = key.split(".");
    if (field) next[group][field] = local;
    else next[group] = local;
    if (group === "facts" || group === "sources") {
      next.facts.confirmed = false;
      for (const k of Object.keys(next.facts)) {
        if (k.startsWith("approved_") && (group === "sources" || k === "approved_" + field))
          next.facts[k] = "";
      }
    }
  }
  return next;
}

export function selectedText(parts, selected, current) {
  const replace = selected.includes("opening") || selected.includes("local");
  const blocks = replace || !current ? [] : [current];
  for (const part of parts) {
    if (selected.includes(part.id) && (replace || !current.split("\n\n").includes(part.text)))
      blocks.push(part.text);
  }
  return blocks.join("\n\n");
}
