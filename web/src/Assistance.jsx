import {shopMode} from "./shop";
import React, { useState, useEffect } from "react";
import { Camera, PencilLine } from "@phosphor-icons/react";
import { roles, editable, selectedText } from "./data";

const targets = {
  vision: "Photo interview",
  all: "All fields",
  title: "Title",
  description: "Description",
  tags: "Tags",
  copy: "Title & description",
};
const modeLabel = {
  disabled: "Off",
  fixture: "Offline demo",
  local: "Free · Local",
  gemini: shopMode ? "Paid" : "Google direct · Paid",
  openrouter: shopMode ? "Paid" : "OpenRouter · Paid",
  plan: "ChatGPT plan",
};
const display = (value) => (Array.isArray(value) ? value.join(", ") : value);
const label = (job) => job.name || targets[job.target] || "Detail";

function Quote({
  Photo,
  api,
  path,
  server,
  run,
  dirty,
  kind,
  options,
  ready,
  submitted,
}) {
  const [quote, set] = useState(null);
  const [maskReady, setMaskReady] = useState(null);
  const detail = options.preset_id === "detail";
  const valid =
    quote &&
    !dirty &&
    quote.revision === server.revision &&
    JSON.stringify(quote.payload.options) === JSON.stringify(options);
  function request() {
    set(null);
    run(async (d) => {
      const payload = { expected_revision: d.revision, kind, options };
      const result = await api(path + "/quote", "POST", payload);
      set({ ...result, payload, key: crypto.randomUUID() });
    });
  }
  function submit() {
    run(async (d) => {
      if (
        d.revision !== quote.revision ||
        Date.parse(quote.expires_at) <= Date.now()
      ) {
        set(null);
        throw Error("The quote expired. Check the price again.");
      }
      await api(
        path + "/jobs",
        "POST",
        { ...quote.payload, quote_id: quote.quote_id },
        quote.key,
      );
      set(null);
      submitted();
    });
  }
  if (!ready) return null;
  return (
    <div className="row quote">
      <button onClick={request}>{options.saved_studio ? "Preview mask" : detail ? "Check crop" : "Check price"}</button>
      {valid && (
        <>
          <div>
            <strong>
              {shopMode ? quote.price : <>{quote.currency}{" "}
              {Number(quote.maximum_debit) === 0 ? "0.00" : quote.maximum_debit}{" "}
              maximum</>}
            </strong>
            <small>
              Valid until {new Date(quote.expires_at).toLocaleTimeString()} ·{" "}
              {shopMode ? "One request" : quote.available_balance + " available"}
            </small>
          </div>
          {!shopMode && kind === "copy" && <small>{modeLabel[quote.mode]} · {quote.model}</small>}
          {quote.mode === "plan" && (
            <p className="warning">Uses your ChatGPT plan limits or credits. No Studio debit.</p>
          )}
          {!shopMode && quote.mode === "openrouter" && (
            <p className="warning">Uses paid OpenRouter credits. The maximum shown is your Studio debit.</p>
          )}
          {kind === "copy" && quote.mode !== "fixture" && (
            <p>{options.target === "vision" ? "Only the selected product photos" : "Only confirmed facts"} will be shared with the selected provider. No automatic fallback.</p>
          )}
          {quote.mode === "gemini" && (
            <p className="warning">
              {kind === "photo"
                ? "Selected images and any use context"
                : options.target === "vision" ? "Selected originals" : "Only confirmed facts"}{" "}
              will be sent to Gemini. This request uses your allowance even if
              you reject the result.
            </p>
          )}
          {options.protection && (
            <figure className="mask-check">
              <Photo
                key={quote.quote_id}
                api={api}
                id={options.inputs[0].image_id}
                alt="Effective foreground mask"
                maskQuote={quote.quote_id}
                onReady={() => setMaskReady(quote.quote_id)}
              />
              <figcaption>
                {options.saved_studio ? "White stays unchanged. Check that the mask covers the product."
                  : "White stays original. Black receives the new background. Check edges before starting."}
              </figcaption>
            </figure>
          )}
          <button
            disabled={!!options.protection && maskReady !== quote.quote_id}
            className="primary"
            onClick={submit}
          >
            {detail
              ? "Create free crop"
              : kind === "copy"
                ? options.target === "vision" ? "Analyze selected photos" : "Suggest copy"
                : options.saved_studio ? "Add shadow for free" : "Create image"}
          </button>
        </>
      )}
    </div>
  );
}

function Shot({ spec, catalog, Photo, ...props }) {
  const { api, server } = props;
  const [selected, select] = useState({}),
    [checks, check] = useState({}),
    [context, describe] = useState(""),
    [look, setLook] = useState(catalog.look),
    [square, setSquare] = useState(spec.operation !== "crop"),
    [crop, setCrop] = useState(spec.operation === "crop"),
    [rect, setRect] = useState({ x: 10, y: 10, width: 80, height: 80 });
  const bg = spec.operation === "background";
  const choices = spec.roles.map((role) =>
    server.sources.filter((s) =>
      role === "original" ? s.role !== "setting" : s.role === role,
    ),
  );
  const inputs = choices.map(
    (items, i) =>
      items.find((item) => item.image_id === selected[i]) || items[0],
  );
  const first = inputs[0];
  const [savedId, setSavedId] = useState("");
  const previous = spec.id === "clean_studio"
    ? (catalog.saved_studio || []).filter(x => x.source_id === first?.image_id) : [];
  const reuse = previous.find(x => x.image_id === savedId);
  const missing = inputs.findIndex((item) => !item);
  const duplicate = inputs[1] && first?.digest === inputs[1].digest;
  const need = spec.required_checks;
  const bounds = Object.fromEntries(
    Object.entries(rect).map(([k, v]) => [k, v / 100]),
  );
  const options = {
    preset_id: spec.id,
    version: spec.version,
    look,
    inputs: inputs.map(
      (item) => item && { image_id: item.image_id, role: item.role },
    ),
    framing: !reuse && square ? "square" : "original",
    ...(reuse ? { saved_studio: reuse.image_id } : {}),
    ...(bg ? { protection: bounds } : crop ? { crop: bounds } : {}),
    ...checks,
    ...(context ? { context } : {}),
  };
  const ready =
    (spec.enabled || !!reuse) &&
    missing < 0 &&
    !duplicate &&
    need.every((k) => checks[k]) &&
    (!spec.requires_context || context.trim());
  function adjust(k, v) {
    const next = { ...rect, [k]: Number(v) };
    next.width = Math.min(next.width, 100 - next.x);
    next.height = Math.min(next.height, 100 - next.y);
    setRect(next);
    check({});
  }
  return (
    <>
      {!!previous.length && (
        <label>Studio photo
          <select value={reuse?.image_id || ""} onChange={e => {setSavedId(e.target.value); check({});}}>
            <option value="">{spec.enabled ? "New background · Paid" : "New background unavailable"}</option>
            {previous.map(x => <option key={x.image_id} value={x.image_id}>
              Add shadow for free · {x.image_id}
            </option>)}
          </select>
        </label>
      )}
      {reuse ? <p>Keep this photo and add a contact shadow. The original stays in your library.</p>
             : <p>{spec.instruction}</p>}
      {!spec.enabled && !reuse && <p className="warning">{spec.reason}</p>}
      {missing >= 0 && (
        <p className="warning">
          In Photos, assign an upload to{" "}
          {roles[spec.roles[missing]] || "a product role"}. Confirm your facts
          again after changing photos.
        </p>
      )}
      {duplicate && (
        <p className="warning">
          Choose two different photos. These files are identical.
        </p>
      )}
      {missing < 0 && (
        <div className="crop-layout">
          <div>
            <div
              className={
                "shot-stage" + (!reuse && square && !crop ? " square-stage" : "")
              }
            >
              <div className="crop-preview">
                <Photo api={api} id={reuse?.image_id || first.image_id} alt="Original source" />
                {(crop || bg) && (
                  <span
                    style={{
                      left: rect.x + "%",
                      top: rect.y + "%",
                      width: rect.width + "%",
                      height: rect.height + "%",
                    }}
                  />
                )}
              </div>
            </div>
            {inputs.map((src, i) => (
              <div className="input-role" key={i}>
                {inputs.length > 1 && (
                  <Photo
                    api={api}
                    id={src.image_id}
                    alt={roles[src.role] + " reference"}
                  />
                )}
                <label>
                  {i + 1} · {roles[spec.roles[i]] || "Original photo"}
                  <select
                    value={src.image_id}
                    onChange={(e) => {
                      select({ ...selected, [i]: e.target.value });
                      check({});
                    }}
                  >
                    {choices[i].map((x) => (
                      <option key={x.image_id} value={x.image_id}>
                        Photo {server.sources.indexOf(x) + 1} · {roles[x.role]}
                      </option>
                    ))}
                  </select>
                </label>
              </div>
            ))}
          </div>
          <div>
            {!crop && !reuse && (
              <div className="shot-settings">
                <label>
                  Framing
                  <select
                    value={square ? "square" : "original"}
                    onChange={(e) => setSquare(e.target.value === "square")}
                  >
                    <option value="square">Square</option>
                    <option value="original">Original</option>
                  </select>
                </label>
                {(bg || square) && (
                  <label>
                    {spec.look_policy==="padding"?"Padding only":"Surroundings"}
                    <select
                      value={look}
                      onChange={(e) => setLook(e.target.value)}
                    >
                      {catalog.looks.map((x) => (
                        <option key={x}>{x}</option>
                      ))}
                    </select>
                  </label>
                )}
              </div>
            )}
            {spec.look_policy==="padding" && !crop && square && <small>Only added margins use this look. Square originals keep all their pixels.</small>}
            {spec.operation === "frame" && (
              <label className="tick">
                <input
                  type="checkbox"
                  checked={crop}
                  onChange={(e) => {
                    setCrop(e.target.checked);
                    setSquare(!e.target.checked);
                    check({});
                  }}
                />
                Crop at native resolution
              </label>
            )}
            {(bg || crop) && (
              <>
                <strong>{bg ? "Protected product area" : "Crop area"}</strong>
                <div className="shot-settings">
                  {Object.entries({
                    x: "Left",
                    y: "Top",
                    width: "Width",
                    height: "Height",
                  }).map(([k, name]) => (
                    <label key={k}>
                      {name} · {rect[k]}%
                      <input
                        type="range"
                        min={k.length === 1 ? 0 : 1}
                        max={
                          k.length === 1
                            ? 99
                            : 100 - rect[k === "width" ? "x" : "y"]
                        }
                        value={rect[k]}
                        onChange={(e) => adjust(k, e.target.value)}
                      />
                    </label>
                  ))}
                </div>
              </>
            )}
            {spec.requires_context && (
              <label>
                Use context · props excluded
                <input
                  value={context}
                  maxLength={260}
                  placeholder="On a breakfast table"
                  onChange={(e) => describe(e.target.value)}
                />
              </label>
            )}
            {need.map((k) => (
              <label className="tick" key={k}>
                <input
                  type="checkbox"
                  checked={!!checks[k]}
                  onChange={(e) => check({ ...checks, [k]: e.target.checked })}
                />
                {
                  {
                    confirm_roles:
                      "1 is the product. 2 supplies light and surroundings only.",
                    confirm_contents:
                      "I checked the quantity and accessories against the complete set. Includes " +
                      server.facts.includes +
                      ". Excludes " +
                      (server.facts.excludes || "nothing specified") +
                      ".",
                    confirm_protection:
                      "The box covers the entire product. Preserve its original colors and markings.",
                  }[k]
                }
              </label>
            ))}
            {bg && (
              <small>
                The box guides automatic edge detection. Leave a small margin.
                Check the white silhouette for missing parts or unwanted shadows.
                A transparent PNG uses its own edges.
              </small>
            )}
          </div>
        </div>
      )}
      <Quote Photo={Photo} {...props} options={options} ready={ready} />
    </>
  );
}

function Writer({ catalog, refresh, vision, ...props }) {
  const { api, server, run, Photo } = props;
  const [target, setTarget] = useState("all");
  const [photos, setPhotos] = useState([]);
  const key = "r1.writer." + catalog.preference_scope;
  const routes = catalog.routes.filter((r) => shopMode || !vision || r.provider !== "gemini");
  const valueFor = (r) => r.provider + "/" + r.model;
  const [selection, select] = useState(() => {
    let saved;
    try { saved = localStorage.getItem(key); } catch {}
    if (saved && routes.some(r => valueFor(r) === saved)) return saved;
    if (shopMode && routes.length) return valueFor(routes[0]);
    const initial = routes.find((r) => r.provider === "fixture") ||
      routes.find((r) => r.provider === "openrouter");
    return initial ? valueFor(initial) : "";
  });
  const route = routes.find((r) => valueFor(r) === selection);
  const originals = server.sources.filter((s) => s.role !== "setting");
  const active = photos.filter((id) => originals.some((s) => s.image_id === id));
  function connect() {
    const tab = window.open("about:blank", "_blank");
    run(async () => {
      if (!tab) throw Error("Allow a new tab for ChatGPT sign-in.");
      try {
        const result = await api("/plan/start", "POST", {});
        tab.opener = null;
        tab.location.replace(result.url);
      } catch (err) { tab.close(); throw err; }
    });
  }
  return (
    <>
      {catalog.plan.available && <div className="row">
        {catalog.plan.connected
          ? <button onClick={() => run(async () => {
              try { await api("/plan/disconnect", "POST", {}); } finally { refresh(); }
            })}>Disconnect ChatGPT</button>
          : <button onClick={connect}>Continue with ChatGPT</button>}
        <button onClick={refresh}>Refresh plan models</button>
      </div>}
      <details open={!shopMode}><summary>Model settings</summary><label>Text &amp; vision model
        <select aria-label="Text & vision model" value={route ? selection : ""} onChange={(e) => {
          select(e.target.value);
          try { localStorage.setItem(key, e.target.value); } catch {}
        }}>
          <option value="">Choose a model</option>
          {routes.map((r) => <option key={valueFor(r)} value={valueFor(r)}>{r.label}</option>)}
        </select>
      </label>
      </details>{!route && <p>{routes.length ? "Select an available model to continue." : "Assistance is off. Connect a model or edit manually."}</p>}
      {!shopMode && route && <small>{modeLabel[route.provider]} · {route.model}</small>}
      {vision ? (
        <>
          <p>Choose up to three originals in order. Suggestions stay private until you edit and confirm them in Facts.</p>
          <div className="vision-grid">
            {originals.map(({image_id:id}, index) => (
              <label key={id} className="tick">
                <input type="checkbox" disabled={!active.includes(id) && active.length >= 3}
                  checked={active.includes(id)} onChange={(e) =>
                    setPhotos(e.target.checked ? [...active,id] : active.filter((p) => p !== id))}/>
                <Photo api={api} id={id} /> Original {index+1}
                {active.includes(id) && " · #" + (active.indexOf(id)+1)}
              </label>
            ))}
          </div>
        </>
      ) : (
        <>
          <p>Write from confirmed facts. Private notes and photos stay out of this request.</p>
          <label>Suggest changes to
            <select value={target} onChange={(e) => setTarget(e.target.value)}>
              {Object.entries(targets).filter(([k]) => k !== "vision").map(([k,v]) =>
                <option value={k} key={k}>{v}</option>)}
            </select>
          </label>
        </>
      )}
      {route && <Quote key={selection} {...props} options={{
        target: vision ? "vision" : target, provider: route.provider, model: route.model,
        ...(vision ? {use_photos:true, photo_ids:active} : {})
      }} ready={!vision || active.length>0}/>}
    </>
  );
}
function Review({ job, Photo, api, server, run, path, reset, refresh, dirty, vision, onObservation, answer }) {
  const [sections, setSections] = useState([]),
  [fields, setFields] = useState([]),
    [reason, setReason] = useState("");
  const result = job.result,
    preview = result?.image_id;
  const added =
    preview && server.buyer_photos.some((x) => x.image_id === preview);
  const stale = job.stale || server.revision !== job.revision || dirty;
  const lock = stale || !!job.decision;
  function decide(decision) {
    run(async (d) => {
      if (decision === "accepted" && job.revision !== d.revision)
        throw Error("The draft changed. Request a new version.");
      if (decision === "accepted" && !preview) {
        reset(
          await api(path, "PUT", {
            expected_revision: d.revision,
            proposal_id: job.id,
            fields: sections.length ? [...fields, "description"] : fields,
            ...(sections.length ? { sections } : {}),
          }),
        );
      } else {
        await api("/jobs/" + job.id + "/feedback", "POST", {
          decision,
          reason: decision === "rejected" ? reason : "",
        });
        if (decision === "accepted") {
          const next = editable(d);
          next.buyer_photos.push({ image_id: preview, alt: "" });
          reset(
            await api(path, "PUT", { ...next, expected_revision: d.revision }),
          );
        }
      }
      refresh();
    });
  }
  return (
    <div className="result">
      <h3>
        {label(job)} {job.look && "· " + job.look}
      </h3>
      <p role="status">
        Version {job.revision} · {modeLabel[job.mode] || "Local"} ·{" "}
        {!shopMode && job.model}  {job.decision || job.state.replaceAll("_", " ")}{" "}
        {stale && !added && "· Stale"}
      </p>
      {job.state === "queued" && (
        <button
          onClick={() =>
            run(async () => {
              await api("/jobs/" + job.id + "/cancel", "POST", {});
              refresh();
            })
          }
        >
          Cancel request
        </button>
      )}
      {job.state === "needs_reconciliation" && (
        <p role="alert">
          {job.failure_code === "provider_limit" && "Provider rate limit. "}
          {job.failure_code === "provider_payment" &&
            "Provider billing issue. "}
          The outcome is uncertain. Contact support with job {job.id} before
          trying again.
        </p>
      )}
      {job.state === "failed" && (
        <p role="alert">
          Unable to prepare this request. Check your inputs or continue
          manually.
        </p>
      )}
      {job.state === "succeeded" && (
        <>
          {vision ? (
            <>
              {result.observations.map((item,i) => (
                <div key={i} className="vision-result">
                  <Photo api={api} id={item.image_id} alt={"Photo " + item.photo} />
                  <div>
                    <small>Photo {item.photo} · Check before using</small>
                    <p>{item.detail}</p>
                    {item.blocked ? <small>Needs independent verification</small> :
                      <button disabled={lock || !!answer} onClick={() => onObservation(item.detail)}>Edit visual answer</button>}
                  </div>
                </div>
              ))}
              {!!answer && <small>Clear the visual answer before importing a different suggestion.</small>}
              {result.questions.map((q,i) => <p key={i}>{q}</p>)}
            </>
          ) : preview ? (
            <>
              <div className="crop-layout compare">
                <figure>
                  <Photo api={api} id={job.source_id} alt="Original" />
                  <figcaption>Original</figcaption>
                </figure>
                <figure>
                  <Photo api={api} id={preview} alt={label(job) + " preview"} />
                  <figcaption>
                    {label(job)} · {result.width} × {result.height} px
                  </figcaption>
                </figure>
              </div>
              {added ? (
                <p>In gallery · Check the caption and approval below.</p>
              ) : (
                <p>
                  Check shape, color, markings and item count. Reject any
                  misleading change.
                </p>
              )}
            </>
          ) : (
            <>
              {["title", "description", "tags"]
                .filter((k) => k in result.changes)
                .map((key) => [key, result.changes[key]])
                .map(([key, value]) => (
                  <div key={key} className="proposal">
                    <label className="tick">
                      <input
                        type="checkbox"
                        checked={fields.includes(key)}
                        disabled={lock || !!result.warnings[key] || (key === "description" && !!sections.length)}
                        onChange={(e) =>
                          setFields(
                            e.target.checked
                              ? [...fields, key]
                              : fields.filter((k) => k !== key),
                          )
                        }
                      />
                      Use {key}
                    </label>
                    <div className="diff">
                      <div>
                        <small>Current</small>
                        {display(server.fields[key]) || "—"}
                      </div>
                      <div>
                        <small>Proposed</small>
                        {display(value)}
                      </div>
                    </div>
                    <small>
                      Cited facts ·{" "}
                      {result.sources[key]
                        .map((k) => k.split(".")[1] + " · " + job.evidence[k])
                        .join(" / ")}
                    </small>
                    {key === "description" && result.parts?.length > 0 && (
                      <div className="section-choices">
                        <strong>Choose individual sections</strong>
                        <p>Select an opening to replace the current description. Otherwise selected details are appended to your text.</p>
                        {result.parts.map((part) => (
                          <div key={part.id}>
                            <label className="tick">
                              <input type="checkbox" checked={sections.includes(part.id)}
                                disabled={lock || fields.includes("description") || !!part.warnings.length}
                                onChange={(e) => setSections(e.target.checked
                                  ? [...sections, part.id] : sections.filter((id) => id !== part.id))} />
                              {part.id === "local" ? "Local opening" : part.id === "opening" ? "Writer opening" : "Add " + part.id.slice(6)}
                            </label>
                            <div className="section-text">{part.text}</div>
                            <small>From {part.sources.map((id) => id.slice(6)).join(", ")}</small>
                            {part.warnings.map((w) => <p key={w} role="alert">{w}</p>)}
                          </div>
                        ))}
                        {!!sections.length && (
                          <div className="section-text" aria-live="polite">
                            <strong>After applying</strong>
                            {"\n" + selectedText(result.parts, sections, server.fields.description)}
                          </div>
                        )}
                      </div>
                    )}
                    {key === "description" && !result.parts?.length && result.description_sections?.length > 0 && (
                      <small>
                        Added locally · {result.description_sections.map((k) => k.split(".")[1]).join(", ")}
                      </small>
                    )}
                    {key === "tags" && result.omitted_tags?.length > 0 && (
                      <small>
                        Left out overlapping or accessory-only searches · {result.omitted_tags.join(", ")}
                      </small>
                    )}
                    {key === "tags" && result.added_tags?.length > 0 && (
                      <small>
                        Added locally from confirmed facts · {result.added_tags.join(", ")}
                      </small>
                    )}
                    {result.warnings[key]?.map((w) => (
                      <p role="alert" key={w}>
                        {w}
                      </p>
                    ))}
                  </div>
                ))}
              {result.questions.map((q, i) => (
                <p key={i}>{q} {result.question_field && (
                  <small>Update {result.question_field} in Facts before your next suggestion.</small>
                )}</p>
              ))}
            </>
          )}
          {stale && !job.decision && (
            <p>
              Draft changed. Review the current version and request a new result
              to apply changes.
            </p>
          )}
          {!vision && !stale && !added && job.decision !== "rejected" && (
            <>
              <button
                className="primary"
                disabled={
                  preview
                    ? !server.buyer_photos.length ||
                      server.buyer_photos.length >= 20
                    : !fields.length && !sections.length
                }
                onClick={() => decide("accepted")}
              >
                {preview
                  ? job.preset_id === "detail"
                    ? "Add detail to gallery"
                    : "Add image to gallery"
                  : "Apply selected fields"}
              </button>
              {!job.decision && (
                <div className="row reject">
                  <input
                    aria-label="Rejection reason"
                    maxLength={240}
                    value={reason}
                    placeholder="Reason (optional)"
                    onChange={(e) => setReason(e.target.value)}
                  />
                  <button onClick={() => decide("rejected")}>Reject</button>
                </div>
              )}
            </>
          )}
        </>
      )}
    </div>
  );
}

export default function Assistance(props) {
  const { api, kind, path, server, vision } = props,
    photo = kind === "photo";
  const [catalog, setCatalog] = useState(null),
    [open, setOpen] = useState(false),
    [preset, setPreset] = useState("detail"),
    [rows, setRows] = useState([]),
    [focus, setFocus] = useState(""),
    [pollError, setPollError] = useState(false),
    [reload, setReload] = useState(0);
  const refresh = () => setReload((n) => n + 1);
  useEffect(() => {
    let stop = false,
      timer,
      delay = 600;
    async function load() {
      try {
        const [{ rows }, settings] = await Promise.all([
          api(path + "/jobs"),
          api("/presets"),
        ]);
        if (stop) return;
        setRows(rows.filter((row) => row.kind === kind && !!vision === (row.target === "vision")));
        setCatalog(settings);
        setPollError(false);
        if (!rows.some((x) => ["queued", "running"].includes(x.state))) return;
      } catch {
        if (stop) return;
        setPollError(true);
      }
      timer = setTimeout(load, delay);
      delay = Math.min(6000, delay * 1.6);
    }
    load();
    return () => {
      stop = true;
      clearTimeout(timer);
    };
  }, [api, kind, vision, path, server.revision, reload]);

  const pending = rows.find((j) => ["queued", "running"].includes(j.state));
  const job = pending || rows.find((j) => j.id === focus) || rows[0];
  const spec = catalog?.presets.find((s) => s.id === preset);
  const submitted = () => {
    setFocus("");
    refresh();
  };
  return (
    <section className="panel detail">
      <div className="row">
        <button aria-expanded={open} onClick={() => setOpen(!open)}>
          {photo ? <Camera /> : <PencilLine />}
          {open ? "Close tools" : photo ? "Photo presets" : vision ? "Photo interview" : "Writing assistant"}
        </button>
        <small>
          {photo
            ? catalog &&
              catalog.presets.length +
                " shots · " +
                catalog.presets.filter((x) => x.mode === "local").length +
                " local"
            : shopMode ? (catalog?.routes.length ? "Paid · confirm before generating" : "Manual editing available") : catalog?.routes.length === 1 ? modeLabel[catalog.routes[0].provider] : "Model selection"}{" "}
          {pending
            ? "· " + pending.state
            : job?.state === "succeeded" && server.revision === job.revision && !job.stale && !job.decision
              ? "· Ready to review"
              : ""}
        </small>
      </div>
      {pollError && <p role="alert">Unable to update history. Retrying…</p>}
      {photo && catalog && !pending && (
                <div className="shots">
                  {catalog.presets.map((s) => (
                    <button
                      key={s.id}
                      aria-pressed={open && preset === s.id}
                      onClick={() => {setPreset(s.id); setOpen(true);}}
                    >
                      {s.name}
                      <small>{s.id === "clean_studio" && catalog.saved_studio?.some(photo =>
                        server.sources.some(src => src.image_id === photo.source_id))
                        ? "Free shadow available" : s.enabled ? modeLabel[s.mode] : "Offline"}</small>
                    </button>
                  ))}
                </div>
      )}
      {open && catalog && (
        <>
          {!pending &&
            (photo ? (
              <>
                <Shot
                  key={spec.id}
                  {...props}
                  spec={spec}
                  catalog={catalog}
                  submitted={submitted}
                />
              </>
            ) : (
              <Writer {...props} catalog={catalog} refresh={refresh} submitted={submitted} />
            ))}
          {job && (
            <>
              <Review key={job.id} {...props} job={job} refresh={refresh} />
              <details>
                <summary>Recent results ({rows.length})</summary>
                {rows.map((row) => (
                  <button
                    key={row.id}
                    disabled={!!pending}
                    onClick={() => setFocus(row.id)}
                  >
                    {label(row)} · v{row.revision} ·{" "}
                    {new Date(row.created_at).toLocaleString()} ·{" "}
                    {row.decision || row.state.replaceAll("_", " ")}
                  </button>
                ))}
              </details>
            </>
          )}
        </>
      )}
    </section>
  );
}
