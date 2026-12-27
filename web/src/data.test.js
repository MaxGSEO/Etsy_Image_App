import assert from "node:assert/strict";
import test from "node:test";
import { localEdits, reapply, client, selectedText } from "./data.js";

const base = {
  facts: { color: "red", confirmed: true },
  offer: { price: "23.99", shipping: "Standard" },
  fields: { tags: ["a", "b"] },
  sources: [],
  buyer_photos: [],
};
const latest = structuredClone(base);
latest.offer.price = "42.50";

test("reapplying shipping preserves the price saved in another tab", () => {
  const mine = structuredClone(base);
  mine.offer.shipping = "Express";
  const edits = localEdits(base, mine, latest);
  assert.deepEqual(edits.map((c) => c.key), ["offer.shipping"]);
  assert.deepEqual(reapply(latest, edits, ["offer.shipping"]).offer, {
    shipping: "Express",
    price: "42.50",
  });
});

test("a price collision requires selection and other fields stay independent", () => {
  const mine = structuredClone(base);
  mine.offer.price = "33";
  mine.facts.color = "blue";
  mine.facts.confirmed = false;
  mine.fields.tags.reverse();
  const edits = localEdits(base, mine, latest);
  assert.deepEqual(edits.filter((c) => c.collision).map((c) => c.key), [
    "offer.price",
  ]);
  assert.equal(reapply(latest, edits, ["facts.color"]).facts.confirmed, false);
  const priceOnly = reapply(latest, edits, ["offer.price"]);
  assert.equal(priceOnly.offer.price, "33");
  assert.equal(priceOnly.facts.confirmed, true);
  const tagsOnly = reapply(latest, edits, ["fields.tags"]);
  assert.deepEqual(tagsOnly.fields.tags, ["b", "a"]);
  assert.equal(tagsOnly.offer.price, "42.50");
  assert.deepEqual(localEdits(base, latest, latest), []);
});

function mockClient(t, owner, retryStatus = 200) {
  let session = { user: { id: "A" }, access_token: "old" };
  const auth = {
    getSession: async () => ({ data: { session } }),
    refreshSession: async () => {
      session = { user: { id: owner }, access_token: "new" };
      return { data: { session } };
    },
    signOut: t.mock.fn(async () => {}),
  };
  const calls = [];
  t.mock.method(globalThis, "fetch", async (url, { headers, body }) => {
    calls.push({ url, ...headers, body });
    return new Response("{}", { status: calls.length === 1 ? 401 : retryStatus });
  });
  const save = () => client({ auth }, "shop")("/draft", "PUT", base, "123");
  return { save, calls, auth };
}

test("expired token refresh retries once with original body and key", async (t) => {
  const { save, calls } = mockClient(t, "A");
  await save();
  assert.equal(calls.length, 2);
  assert.equal(calls[0].Authorization, "Bearer old");
  assert.equal(calls[0]["Idempotency-Key"], "123");
  assert.deepEqual(calls[1], { ...calls[0], Authorization: "Bearer new" });
});

test("a different owner cannot receive the replay", async (t) => {
  const { save, calls, auth } = mockClient(t, "B");
  await assert.rejects(save(), /Session changed/);
  assert.equal(calls.length, 1);
  assert.equal(auth.signOut.mock.callCount(), 0);
});

test("two consecutive 401 responses end the invalid local session", async (t) => {
  const { save, calls, auth } = mockClient(t, "A", 401);
  await assert.rejects(save(), /Session expired/);
  assert.equal(calls.length, 2);
  assert.deepEqual(auth.signOut.mock.calls[0].arguments, [{ scope: "local" }]);
});

test("conflict resolution cannot transfer consent between product details", () => {
  const mine = structuredClone(base);
  mine.facts.visual = "Raised rim";
  mine.facts.approved_visual = "Raised rim";
  const remote = structuredClone(latest);
  remote.facts.visual = "Flat rim";
  remote.facts.approved_visual = "Flat rim";
  const edits = localEdits(base, mine, remote);
  assert.deepEqual(edits.map(c => c.key), ["facts.visual"]);
  const merged = reapply(remote, edits, ["facts.visual"]);
  assert.equal(merged.facts.approved_visual, "");
  assert.equal(merged.facts.confirmed, false);
});

test("section preview preserves existing paragraphs unless an opening is selected", () => {
  const parts = [{id: "local", text:"Lead"}, {id:"facts.size", text:"Size"}];
  assert.equal(selectedText(parts, ["facts.size"], "Manual"), "Manual\n\nSize");
  assert.equal(selectedText(parts, ["facts.size"], "Manual\n\nSize"), "Manual\n\nSize");
  assert.equal(selectedText(parts, ["facts.size", "local"], "Manual"), "Lead\n\nSize");
});
