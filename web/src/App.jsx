import React, { useState as use, useEffect } from "react";
import { useRef, useMemo } from "react";
import {
  SquaresFour,
  ImageSquare,
  Sparkle,
  DownloadSimple,
  Plus,
  MagnifyingGlass,
  Funnel,
  ArrowRight,
  ArrowLeft,
  Check,
  Trash,
  UploadSimple,
  X,
  Circle,
  Storefront,
  BookmarkSimple,
  Camera,
} from "@phosphor-icons/react";
import "@fontsource-variable/inter";
import {
  steps,
  stages,
  roles,
  currencies,
  client,
  connect,
  editable,
  localEdits,
  reapply,
  lanes as codes,
} from "./data";

const interview = {
  visual: "What distinctive detail can you see on the product?",
  use: "How is it used?",
  components: "How do the included parts fit together?",
  finish: "What surface finish can you verify?",
  production: "How was it made?",
  condition: "What condition is it in?",
  care: "How should it be cared for?",
};
function reviewFacts(facts) {
  return Object.fromEntries(Object.entries(facts).filter(([k,v]) =>
    k !== "notes" && !k.startsWith("approved_") &&
    (!(k in interview) || facts["approved_" + k] === v)
  ));
}

const AssistanceTools = React.lazy(() => import("./Assistance"));
function Assistance(props) {
  return (
    <React.Suspense fallback={<small>Loading optional tools…</small>}>
      <AssistanceTools {...props} />
    </React.Suspense>
  );
}

const nav = [
  "Board",
  "Photo library",
  "Saved looks",
  "Exports",
  "Shop settings",
];
const icons = [SquaresFour, ImageSquare, Sparkle, DownloadSimple, Storefront];
const lanes = ["In progress", "Needs review", "Ready to export"];
function Heading({ title, sub, children }) {
  return (
    <header>
      <div>
        <h1>{title}</h1>
        <p>{sub}</p>
      </div>
      {children}
    </header>
  );
}

const routes = ["/board", "/library", "/looks", "/exports", "/settings"];
import {shopMode, session as shopSession} from "./shop";
const authPromise = shopMode ? null : connect();
export function App() {
  return shopMode ? <Workspace auth={shopSession} /> : <CloudApp />;
}
function CloudApp() {
  const [auth, A] = use(null),
    [session, T] = use(undefined),
    [error, E] = use("");
  useEffect(() => {
    let sub,
      live = true;
    authPromise
      .then((a) => {
        if (live) {
          A(a);
          sub = a.auth.onAuthStateChange((_, s) => T(s)).data.subscription;
        }
      })
      .catch(() => E("Cannot connect to Listing Studio."));
    return () => {
      live = false;
      sub?.unsubscribe();
    };
  }, []);
  if (!auth || session === undefined)
    return <main>{error || "Opening studio…"}</main>;
  return session ? (
    <Workspace key={session.user.id} auth={auth} />
  ) : (
    <Login auth={auth} />
  );
}
function Login({ auth }) {
  const [email, M] = use(""),
    [otp, O] = use(""),
    [sent, S] = use(false),
    [busy, B] = use(false),
    [error, E] = use("");
  async function submit(e, resend = false) {
    e.preventDefault();
    B(true);
    E("");
    try {
      const { error } =
        sent && !resend
          ? await auth.auth.verifyOtp({
              email,
              token: otp.trim(),
              type: "email",
            })
          : await auth.auth.signInWithOtp({
              email,
              options: { shouldCreateUser: false },
            });
      if (error) throw error;
      S(true);
      O("");
    } catch (e) {
      E(e.message);
    } finally {
      B(false);
    }
  }
  return (
    <main className="login">
      <form className="panel" onSubmit={submit}>
        <div className="brand">
          <img src="/6.png" alt="" />
          Listing Studio
        </div>
        <h1>{sent ? "Check your email" : "Welcome back"}</h1>
        <p>
          {sent
            ? "Enter the code sent to " + email + "."
            : "Sign in with your invited shop email."}
        </p>
        {sent ? (
          <label>
            Sign-in code
            <input
              inputMode="numeric"
              autoComplete="one-time-code"
              required
              value={otp}
              onChange={(e) => O(e.target.value)}
            />
          </label>
        ) : (
          <label>
            Email
            <input
              type="email"
              required
              value={email}
              onChange={(e) => M(e.target.value.trim())}
            />
          </label>
        )}
        <button className="primary" disabled={busy}>
          {busy ? "Please wait…" : sent ? "Sign in" : "Send code"}
          <ArrowRight />
        </button>
        {sent && (
          <div className="row">
            <button
              type="button"
              onClick={(e) => submit(e, true)}
              disabled={busy}
            >
              Resend code
            </button>
            <button type="button" onClick={() => S(false)}>
              Change email
            </button>
          </div>
        )}
        {error && <p role="alert">{error}</p>}
      </form>
    </main>
  );
}
function Photo({ api, id, alt = "", className, maskQuote, onReady }) {
  const [src, V] = use("");
  useEffect(() => {
    let live = true,
      u;
    V("");
    api(
      "/images/" +
        id +
        "/preview" +
        (maskQuote ? "?mask_quote=" + maskQuote : ""),
    )
      .then((r) => r.blob())
      .then((b) => {
        if (live) {
          u = URL.createObjectURL(b);
          V(u);
        }
      })
      .catch(() => {
        if (live) V("error");
      });
    return () => {
      live = false;
      if (u) URL.revokeObjectURL(u);
    };
  }, [id, api, maskQuote]);
  return src && src !== "error" ? (
    <img src={src} className={className} alt={alt} onLoad={onReady} />
  ) : (
    <span className="missing">
      {src
        ? maskQuote
          ? "Cannot isolate the product. Use a clearer cutout or a smaller box and check the price again."
          : "Photo unavailable"
        : "Loading…"}
    </span>
  );
}
function Workspace({ auth }) {
  const [shop, W] = use(null),
    [route, R] = use(location.pathname + location.search),
    [err, E] = use(""),
    guard = useRef(null);
  const api = useMemo(() => client(auth, shop?.id), [auth, shop?.id]);
  const path = route.split("?")[0],
    page = routes.indexOf(path),
    [, area, id, step] = path.split("/");
  async function go(next, pop = false) {
    if (guard.current && !(await guard.current())) {
      if (pop) history.pushState({}, "", route);
      return;
    }
    E("");
    R(next);
    if (!pop) history.pushState({}, "", next);
    window.scrollTo(0, 0);
  }
  useEffect(() => {
    client(auth)("/api/me")
      .then((d) => {
        W(d.workspace || false);
        if (d.workspace && (path === "/" || path === "/sign-in"))
          go(d.workspace.settings_version === 1 ? "/setup" : "/board");
      })
      .catch((e) => E(e.message));
  }, []);
  useEffect(() => {
    function back() {
      go(location.pathname + location.search, true);
    }
    window.addEventListener("popstate", back);
    return () => window.removeEventListener("popstate", back);
  }, [route]);
  async function logout() {
    if (!guard.current || (await guard.current())) {
      history.replaceState({}, "", "/sign-in");
      await auth.auth.signOut({ scope: "local" });
    }
  }
  if (!shop)
    return (
      <main>
        <p>
          {err ||
            (shop === false
              ? "Your invitation is awaiting workspace access."
              : "Opening your shop…")}
        </p>
        <button onClick={logout}>Sign out</button>
      </main>
    );
  return (
    <>
      <aside>
        <div className="brand">
          <img src="/6.png" alt="" />
          Listing Studio
        </div>
        <nav>
          {nav.slice(0, 4).map((v, i) => {
            const Icon = icons[i];
            return (
              <button
                key={v}
                className={page === i ? "active" : ""}
                onClick={() => go(routes[i])}
              >
                <Icon />
                {v}
              </button>
            );
          })}
        </nav>
        <button className="shop" onClick={() => go("/settings")}>
          <img src="/7.png" alt="" />
          {shop.name}
        </button>
      </aside>

      <main>
        {err && <p role="alert">{err}</p>}
        {area === "products" ? (
          id === "new" ? (
            <NewProduct api={api} go={go} />
          ) : (
            <Editor key={route} {...{ api, go, guard, id, step, route }} />
          )
        ) : page === 1 || page === 3 ? (
          <Library key={route} {...{ api, go, page }} />
        ) : page === 4 || page === 2 || path === "/setup" ? (
          <Settings key={route} {...{ api, shop, W, go, logout, path }} />
        ) : (
          <Board key={route} {...{ api, go }} archived={path === "/archive"} />
        )}
      </main>
    </>
  );
}
function Board({ api, go, archived }) {
  const [query, Q] = use(""),
    [practice, showPractice] = use(false),
    [filter, F] = use(-1),
    [menu, M] = use(false),
    [data, D] = use({ rows: [] }),
    [error, E] = use(""),
    seq = useRef(0);
  const title = archived ? "Archived products" : "Listing board",
    shown = data.rows;
  function open(x) {
    go("/products/" + x.id + "/" + x.next_step);
  }
  function add() {
    go("/products/new");
  }
  async function load(i) {
    const n = ++seq.current;
    try {
      const results = await Promise.all(
        (i == null ? [0, 1, 2] : [i]).map((j) =>
          api(
            "/listings?archived=" +
              archived +
              (shopMode ? "&practice="+(practice || archived || !!query) : "") +
              "&lane=" +
              codes[j] +
              "&q=" +
              encodeURIComponent(query) +
              "&cursor=" +
              (i == null ? 0 : data.more[i]),
          ),
        ),
      );
      if (n !== seq.current) return;
      const more =
        i == null
          ? results.map((x) => x.next_cursor)
          : data.more.map((x, j) => (j === i ? results[0].next_cursor : x));
      D({
        rows: [
          ...(i == null ? [] : data.rows),
          ...results.flatMap((x) => x.rows),
        ],
        counts: results[0].counts,
        more,
      });
      E("");
    } catch (e) {
      E(e.message);
    }
  }
  useEffect(() => {
    const t = setTimeout(() => load(), 180);
    return () => {
      clearTimeout(t);
      seq.current++;
    };
  }, [query, practice]);
  return (
    <>
      <Heading
        title={title}
        sub="Prepare your Etsy listings from original photos to export."
      >
        <time>
          {new Date().toLocaleDateString("en-US", {
            month: "long",
            day: "numeric",
            year: "numeric",
          })}
        </time>
      </Heading>
      <div className="tools">
        <button className="primary" onClick={add}>
          <Plus />
          New product
        </button>
        {shopMode && !archived && !query && <button aria-pressed={practice} onClick={()=>showPractice(!practice)}>{practice ? "Hide practice" : "Show practice"}</button>}
        <label className="search">
          <MagnifyingGlass />
          <input
            type="search"
            aria-label="Search products"
            placeholder="Search products..."
            value={query}
            onChange={(e) => Q(e.target.value)}
          />
        </label>
        <button
          className={filter >= 0 ? "active" : ""}
          aria-label="Filter by status"
          onClick={() => M(!menu)}
        >
          <Funnel />
        </button>
        {menu && (
          <div className="menu">
            {["All stages", ...lanes].map((v, i) => (
              <button
                key={v}
                onClick={() => {
                  F(i - 1);
                  M(false);
                }}
              >
                {v}
                {filter === i - 1 && <Check />}
              </button>
            ))}
          </div>
        )}
      </div>
      {filter >= 0 && (
        <button className="link" onClick={() => F(-1)}>
          Show all stages <X />
        </button>
      )}
      {error && <p role="alert">{error}</p>}
      {archived && <button onClick={() => go("/board")}>Back to board</button>}
      <section className="board">
        {lanes.map((title, i) => {
          const list = shown.filter((x) => x.lane === codes[i]);
          return filter !== -1 && filter !== i ? null : (
            <article key={title}>
              <h2>
                <Circle weight="fill" />
                {title}
                <small>{data.counts?.[codes[i]] || 0}</small>
              </h2>
              {list.map((x) => (
                <button className="tile" key={x.id} onClick={() => open(x)}>
                  {x.cover ? (
                    <Photo api={api} id={x.cover} />
                  ) : (
                    <div className="missing">
                      <Camera />
                      Add photos
                    </div>
                  )}
                  {x.simulation && <small>Practice only</small>}
                  <strong>{x.name || "Untitled product"}</strong>
                  <span>
                    {i === 2 ? <DownloadSimple /> : <ArrowRight />}
                    {["Continue listing", "Review listing", "Export ZIP"][i]}
                  </span>
                </button>
              ))}
              {data.more?.[i] != null && (
                <button onClick={() => load(i)}>Load more</button>
              )}
              {!list.length && (
                <p>{query ? "No matches" : "No products here yet"}</p>
              )}
            </article>
          );
        })}
      </section>
    </>
  );
}
function NewProduct({ api, go }) {
  const [err, E] = use(""),
    [busy, B] = use(false),
    key = useRef(crypto.randomUUID());
  return (
    <>
      <button className="link" onClick={() => go("/board")}>
        <ArrowLeft />
        Board
      </button>
      <form
        className="panel"
        onSubmit={async (e) => {
          e.preventDefault();
          B(true);
          try {
            const d = await api(
              "/listings",
              "POST",
              Object.fromEntries(new FormData(e.target)),
              key.current,
            );
            go("/products/" + d.listing_id + "/photos");
          } catch (e) {
            E(e.message);
            B(false);
          }
        }}
      >
        <h1>New product</h1>
        <label>
          Product name
          <input
            required
            name="name"
            maxLength={160}
            onChange={() => (key.current = crypto.randomUUID())}
          />
        </label>
        <label>
          SKU (optional)
          <input
            name="sku"
            maxLength={64}
            onChange={() => (key.current = crypto.randomUUID())}
          />
        </label>
        <button className="primary" disabled={busy}>
          Continue to photos
          <ArrowRight />
        </button>
        <p role="alert">{err}</p>
      </form>
    </>
  );
}
function Settings({ api, shop, W, go, logout, path }) {
  const [x, X] = use(shop),
    [note, N] = use("");
  const looks = path === "/looks";
  async function save() {
    try {
      const { id, ...data } = x;
      const next = await api("/settings", "PATCH", data);
      W(next);
      X(next);
      N("Saved");
      if (path === "/setup") go("/board");
    } catch (e) {
      N(e.message);
    }
  }
  return (
    <>
      <Heading
        title={
          looks
            ? "Saved looks"
            : path === "/setup"
              ? "Set up your shop"
              : "Shop settings"
        }
        sub={
          looks
            ? "Default for future photo work. Originals stay unchanged."
            : "English listings · Manual export"
        }
      />
      <div className="panel">
        {!looks && (
          <>
            <label>
              Shop name
              <input
                value={x.name}
                onChange={(e) => X({ ...x, name: e.target.value })}
              />
            </label>
            <label>
              Default currency
              <select
                value={x.currency}
                onChange={(e) => X({ ...x, currency: e.target.value })}
              >
                {currencies.map((c) => (
                  <option key={c}>{c}</option>
                ))}
              </select>
            </label>
          </>
        )}
        <h3>Default look</h3>
        <div className="row">
          {["Neutral", "Warm"].map((l) => (
            <button
              key={l}
              className={l === x.look ? "active" : ""}
              onClick={() => X({ ...x, look: l })}
            >
              {l}
              {x.look === l && <Check />}
            </button>
          ))}
        </div>
        <button className="primary" onClick={save}>
          {looks ? "Save look" : "Save changes"}
        </button>
        <p role="alert">{note}</p>
      </div>
      {!looks && (
        <div className="row">
          <button onClick={() => go("/archive")}>Archived products</button>
          <button onClick={logout}>Sign out</button>
          {!shopMode && <button
            className="link"
            onClick={async () => {
              if (
                confirm(
                  "Request deletion of this workspace and its contents? An operator will review the request.",
                )
              )
                try {
                  await api("/deletion-requests", "POST", {
                    confirmed: true,
                    scope: "workspace",
                  });
                  N("Deletion request submitted.");
                } catch (e) {
                  N(e.message);
                }
            }}
          >
            Request deletion
          </button>}
        </div>
      )}
    </>
  );
}
function Library({ api, go, page }) {
  const images = page === 1,
    [items, D] = use([]),
    [more, M] = use(null),
    [note, N] = use("Loading…");
  async function load(cursor = 0) {
    try {
      const x = await api(
        (images ? "/images" : "/exports") + "?cursor=" + cursor,
      );
      D([...items, ...x.rows]);
      M(x.next_cursor);
      N(x.rows.length ? "" : "Nothing here yet.");
    } catch (e) {
      N(e.message);
    }
  }
  useEffect(() => {
    load();
  }, []);
  return (
    <>
      <Heading
        title={nav[page]}
        sub={
          images
            ? "Open a product to manage its photos."
            : "Open a read-only snapshot of a requested pack."
        }
      />
      <p>{note}</p>
      <div className={images ? "grid" : ""}>
        {items.map((x) => (
          <button
            key={x.id}
            className={images ? "tile" : "log"}
            onClick={() => images && !x.listing_id ? window.open("/api/outputs/"+encodeURIComponent(x.id),"_blank","noopener") :
              go(
                "/products/" +
                  x.listing_id +
                  (images ? "/photos" : "/review?revision=" + x.revision),
              )
            }
          >
            {images ? <Photo id={x.id} api={api} /> : <DownloadSimple />}
            <strong>{x.name}</strong>
            {!images && (
              <small>
                v{x.revision} · {x.status} ·{" "}
                {new Date(x.requested_at).toLocaleString()}
              </small>
            )}
          </button>
        ))}
      </div>
      {more != null && <button onClick={() => load(more)}>Load more</button>}
    </>
  );
}
function Existing({ api, id, src, add, gallery=false }) {
  const [items, D] = use([]),
    [open, O] = use(false),
    [err, E] = use("");
  async function load() {
    if (open) {
      O(false);
      return;
    }
    try {
      let cursor = 0,
        rows = [];
      while (cursor != null) {
        const x = await api("/images?listing_id=" + id + (shopMode ? "&gallery=" + gallery : "") + "&cursor=" + cursor);
        rows.push(...x.rows);
        cursor = x.next_cursor;
      }
      D(rows);
      O(true);
      E("");
    } catch (e) {
      E(e.message);
    }
  }
  const available = items.filter((x) => !src.some((y) => y.image_id === x.id));
  return (
    <>
      <button className="link" onClick={load}>
        {open ? "Hide library" : gallery ? "Add a saved photo" : "Use a previous upload"}
      </button>
      {err && <p>{err}</p>}
      {open && (
        <div className="row">
          {available.length ? (
            available.map((x) => (
              <button
                className="mini"
                key={x.id}
                disabled={src.length >= 20}
                onClick={() => add(x.id)}
              >
                <Photo api={api} id={x.id} />
                {shopMode && <small>{x.name}</small>} Attach
              </button>
            ))
          ) : (
            <small>No unused photos for this product.</small>
          )}
        </div>
      )}
    </>
  );
}
function VisualReview({ sources, api, path, run, answer, onUse }) {
  const [choice, choose] = use(0);
  const [result, setResult] = use(null);
  const originals = sources.filter((s) => s.role !== "setting");
  const photo = originals[choice];
  if (!photo) return null;
  const inspect = () => run(async (d) => {
    setResult(null);
    const data = await api(path + "/observations/" + photo.image_id + "?revision=" + d.revision);
    setResult(data);
  });
  return (
    <section className="visual-review">
      <h3>Read the product photo</h3>
      <p>Check the outline and colors locally for free. Lighting can change how colors appear.</p>
      <div className="row">
        {originals.map((source, index) => (
          <button key={source.image_id} className="mini"
            aria-label={"Analyze original " + (index + 1)}
            aria-pressed={index === choice}
            onClick={() => { choose(index); setResult(null); }}>
            <Photo api={api} id={source.image_id} />
          </button>
        ))}
      </div>
      <button onClick={inspect}>Analyze photo {choice + 1}</button>
      {result?.image_id === photo.image_id && (
        <div aria-live="polite">
          <p>Photo {choice + 1} · Sampled colors</p>
          <div className="row">
            {result.colors.map((hex) => (
              <small key={hex}><i style={{backgroundColor: hex}} />{hex}</small>
            ))}
          </div>
          <p>
            {result.observations.some((item) => /opening|open space/i.test(item))
              ? "What forms the opening? Check that it belongs to the product."
              : "Which curve, edge or pose gives the piece its shape?"}
            {" "}Choose a starting point, then edit and confirm the visual detail for writing.
          </p>
          <div className="row">
            {result.observations.map((text) => (
              <button key={text} disabled={!!answer} onClick={() => onUse(text)}>
                {text}
              </button>
            ))}
          </div>
          {answer && <small>Clear the visual answer to choose another observation.</small>}
        </div>
      )}
    </section>
  );
}

function Editor({ api, go, guard, id, step, route }) {
  const path = "/listings/" + id,
    historical = route.includes("?revision="),
    url = (i) => "/products/" + id + "/" + stages[i];
  const exportKey = useRef(crypto.randomUUID());
  const [server, D] = use(null),
    [form, F] = use(null),
    [status, N] = use("Loading…"),
    [error, E] = use(""),
    [busy, B] = use(false),
    [conflict, C] = use(null),
    [selected, K] = use([]),
    [rights, T] = use(false),
    [saved, Z] = use(null),
    [retryFiles, setRetryFiles] = use([]),
    [retryPath, setRetryPath] = use(null),
    [cover, H] = use(0);
  const interviewRef = useRef();
  const current = useRef(),
    base = useRef(),
    dirty = useRef(false),
    timer = useRef(),
    saving = useRef(),
    pending = useRef(),
    blocked = useRef(false),
    working = useRef(false);
  const s = stages.indexOf(step),
    limit = stages.indexOf(server?.next_step);
  useEffect(() => {
    if (saved) return () => URL.revokeObjectURL(saved.href);
  }, [saved]);
  function reset(d) {
    base.current = d;
    current.current = editable(d);
    dirty.current = false;
    blocked.current = false;
    pending.current = null;
    C(null);
    T(false);
    K([]);
    D(d);
    F(current.current);
    N("Saved");
    E("");
  }
  async function flush() {
    clearTimeout(timer.current);
    if (blocked.current) return false;
    if (saving.current) return saving.current;
    if (!dirty.current) return true;
    saving.current = (async () => {
      try {
        while (dirty.current) {
          const sent = current.current;
          const body = {
            ...sent,
            fields: {
              ...sent.fields,
              tags: sent.fields.tags.map((t) => t.trim()).filter(Boolean),
            },
            expected_revision: base.current.revision,
          };
          // The seller can recheck facts before autosave commits the change.
          // Save the changed inputs first, then confirm that exact revision.
          const reconfirm =
            sent.facts.confirmed &&
            base.current.facts.confirmed &&
            Object.keys(sent.facts).some(
              (k) => sent.facts[k] !== base.current.facts[k],
            );
          if (reconfirm) body.facts = { ...sent.facts, confirmed: false };
          if (!pending.current)
            pending.current = {
              body,
              key: crypto.randomUUID(),
              sent,
              reconfirm,
            };
          const attempt = pending.current;
          N("Saving…");
          const d = await api(path, "PUT", attempt.body, attempt.key);
          pending.current = null;
          D(d);
          base.current = d;
          if (current.current === attempt.sent && !attempt.reconfirm) {
            dirty.current = false;
            if (d.facts.confirmed !== sent.facts.confirmed) {
              current.current = { ...sent, facts: d.facts };
              F(current.current);
            }
          }
        }
        E("");
        N("Saved");
        return true;
      } catch (e) {
        N("Unsaved changes");
        E(e.message);
        if (e.status) pending.current = null;
        if (e.code === "revision_conflict") {
          blocked.current = true;
          try {
            C(await api(path));
          } catch (e) {
            blocked.current = false;
            E(e.message);
          }
        }
        return false;
      } finally {
        saving.current = null;
      }
    })();
    return saving.current;
  }
  useEffect(() => {
    let live = true;
    api(path + location.search)
      .then((d) => {
        if (!live) return;
        reset(d);
        if (
          !historical &&
          !d.archived_at &&
          (s < 0 || s > stages.indexOf(d.next_step))
        )
          go(url(stages.indexOf(d.next_step)));
      })
      .catch((e) => E(e.message));
    guard.current = () => !working.current && flush();
    function leave(e) {
      if (dirty.current || working.current) {
        e.preventDefault();
        e.returnValue = "";
      }
    }
    window.addEventListener("beforeunload", leave);
    return () => {
      live = false;
      guard.current = null;
      clearTimeout(timer.current);
      window.removeEventListener("beforeunload", leave);
    };
  }, []);
  function patch(changes) {
    current.current = { ...current.current, ...changes };
    F(current.current);
    dirty.current = true;
    T(false);
    N("Unsaved changes");
    E("");
    clearTimeout(timer.current);
    timer.current = setTimeout(flush, 750);
  }
  async function run(fn) {
    if (working.current) return;
    working.current = true;
    B(true);
    E("");
    let next;
    try {
      if (await flush()) next = await fn(base.current);
    } catch (e) {
      E(e.message);
      if (e.code === "revision_conflict") {
        blocked.current = true;
        C(await api(path));
      }
    } finally {
      working.current = false;
      B(false);
    }
    if (typeof next === "string") go(next);
  }
  if (!form)
    return (
      <>
        <button onClick={() => go("/board")}>Board</button>
        <p>{error || status}</p>
      </>
    );
  const p = form,
    photos = p.buyer_photos,
    src = p.sources;
  const change = (group, k, value) =>
    patch(
      group
        ? {
            [group]: {
              ...p[group],
              [k]: value,
              ...(group === "facts" ? { confirmed: false } : {}),
              ...(group === "facts" && k in interview ? { ["approved_" + k]: "" } : {}),
            },
          }
        : { [k]: value },
    );
  const field = (group, k, label, opt = {}) => (
    <label>
      {label}
      <input
        value={(group ? p[group] : p)[k] ?? ""}
        onChange={(e) => change(group, k, e.target.value)}
        {...opt}
      />
    </label>
  );
  const select = (key, label, choices) => (
    <label>
      {label}
      <select
        value={p.offer[key]}
        onChange={(e) => change("offer", key, e.target.value)}
      >
        {choices.map((v) => (
          <option key={v} value={v}>
            {v || "Select…"}
          </option>
        ))}
      </select>
    </label>
  );
  const buy = (list) => patch({ buyer_photos: list });
  const attach = (list, slots) =>
    patch({
      sources: list,
      buyer_photos: slots.filter((slot) => {
        const parent = server.buyer_photos.find(
          (x) => x.image_id === slot.image_id,
        )?.parent_id;
        return (
          !parent ||
          list.some((x) => x.image_id === parent && x.role !== "setting")
        );
      }),
      facts: { ...p.facts, confirmed: false,
        ...Object.fromEntries(Object.keys(p.facts).filter(k => k.startsWith("approved_")).map(k => [k, ""])),
      },
    });
  function upload(batch) {
    run(async (d) => {
      const { sources: list, buyer_photos: slots } = editable(d);
      if (batch.length + list.length > 20)
        throw Error("Select up to 20 photos.");
      for (const [index, { file, key }] of batch.entries()) {
        const data = new FormData();
        data.append("file", file);
        let img;
        try {
          img = await api(path + "/images", "POST", data, key);
        } catch (error) {
          setRetryFiles(batch.slice(index));
          throw error;
        }
        setRetryFiles([]);
        if (list.some((item) => item.image_id === img.id)) continue;
        list.push({ image_id: img.id, role: "product" });
        slots.push({ image_id: img.id, alt: "" });
        attach([...list], [...slots]);
      }
      await flush();
    });
  }
  function move(i, j) {
    const next = [...photos];
    [next[i], next[j]] = [next[j], next[i]];
    buy(next);
  }
  function approve(image_id, ok) {
    run(async (d) => {
      const next = await api(path + "/gallery/approve", "POST", {
        expected_revision: d.revision,
        ...(ok
          ? {
              asset_ids: [image_id],
              unedited:
                d.buyer_photos.find((x) => x.image_id === image_id)
                  .operation === "upload",
            }
          : { revoke_ids: [image_id] }),
      });
      reset(next);
    });
  }
  function next() {
    run(async (d) => {
      if (s === 4) {
        reset(
          await api(path + "/review", "POST", {
            expected_revision: d.revision,
            accepted: true,
            acknowledgement_version: 1,
          }),
        );
        return url(5);
      }
      const pos = stages.indexOf(d.next_step);
      if (pos <= s)
        throw Error(
          d.issues
            .filter((i) => i.step === d.next_step)
            .map((i) => i.message)
            .join(" "),
        );
      return url(s + 1);
    });
  }
  function download(retry = false) {
    run(async (d) => {
      const result = retry
        ? { download_path: retryPath }
        : await api(
            path + "/exports",
            "POST",
            {
              expected_revision: d.revision,
            },
            exportKey.current,
          );
      setRetryPath(result.download_path);
      const res = await api(result.download_path);
      const blob = await res.blob();
      const name = res.headers.get("content-disposition").split('"')[1];
      const link = document.createElement("a");
      link.href = URL.createObjectURL(blob);
      link.download = name;
      document.body.append(link);
      link.click();
      link.remove();
      Z({ blob, name, href: link.href });
      setRetryPath(null);
    });
  }
  const changes = conflict
    ? localEdits(editable(server), p, editable(conflict))
    : [];
  const show =
    photos[cover] || photos[0] || src.find((x) => x.role !== "setting");
  const preview = show && (
    <>
      <Photo api={api} id={show.image_id} className="hero" alt={show.alt} />
      <div className="row">
        {photos.map((x, j) => (
          <button
            key={x.image_id}
            type="button"
            aria-label={"View photo " + (j + 1)}
            className={"mini " + (show === x ? "active" : "")}
            onClick={() => H(j)}
          >
            <Photo api={api} id={x.image_id} />
          </button>
        ))}
      </div>
    </>
  );
  function useObservation(text) {
    change("facts", "visual", text);
    interviewRef.current.open = true;
    interviewRef.current.querySelector("input").focus();
  }
  const locked = historical || server.archived_at;
  const archive = () =>
    run(async (d) => {
      await api(path + (d.archived_at ? "/restore" : "/archive"), "POST", {
        expected_revision: d.revision,
      });
      return "/board";
    });
  return (
    <>
      <div className="row">
        <button className="link" onClick={() => go("/board")}>
          <ArrowLeft />
          Board
        </button>
        <small>
          {server.simulation && "Practice only · "} {locked ? "Read only" : status} · v{server.revision}
        </small>
        {!historical && (
          <button className="link" disabled={busy} onClick={archive}>
            {server.archived_at ? "Restore product" : "Archive product"}
          </button>
        )}
        {historical && (
          <button onClick={() => go(url(5))}>Open current listing</button>
        )}
      </div>
      <h1 className="product">{p.name}</h1>
      {shopMode && server.simulation && !historical && <details className="panel">
        <summary>Start a working draft from this practice listing</summary>
        <p>Keep the photos, text and product notes. Confirm facts, review the photos and enter the actual offer in a separate draft.</p>
        <form onSubmit={event=>{
          event.preventDefault();
          const data=Object.fromEntries(new FormData(event.currentTarget));
          run(async()=>{const copy=await api(path+"/duplicate","POST",data); return "/products/"+copy.listing_id+"/"+copy.next_step;});
        }}>
          <label>New product name<input required name="name" maxLength={160}/></label>
          <label>New SKU<input required name="sku" maxLength={64}/></label>
          <button disabled={busy}>Create working draft</button>
        </form>
      </details>}
      {!locked && (
        <div className="steps">
          {steps.map((v, i) => (
            <button
              key={v}
              disabled={busy || i > limit}
              className={s === i ? "active" : ""}
              onClick={() => go(url(i))}
            >
              {i < limit ? <Check /> : i + 1} {v}
            </button>
          ))}
        </div>
      )}
      {error && (
        <div role="alert" className="warning">
          {error}{" "}
          {dirty.current && !conflict && (
            <button onClick={flush}>Retry save</button>
          )}{" "}
          {dirty.current && !conflict && (
            <button onClick={() => reset(server)}>
              Discard unsaved changes
            </button>
          )}
        </div>
      )}
      {conflict && (
        <div className="panel">
          <h2>Compare with version {conflict.revision}</h2>
          <p>
            Choose which local fields to keep. Other fields will use the latest
            saved version.
          </p>
          {changes.map(({ key: k, local, remote, collision }) => (
            <label key={k} className="tick">
              <input
                type="checkbox"
                onChange={(e) =>
                  K(
                    e.target.checked
                      ? [...selected, k]
                      : selected.filter((x) => x !== k),
                  )
                }
              />
              <span>
                {k}
                {collision && " · Changed in both versions"}
                {Array.isArray(local) && " · Replaces the whole list"}
                <br />
                Mine · {JSON.stringify(local)}
                <br />
                Latest · {JSON.stringify(remote)}
              </span>
            </label>
          ))}
          <div className="row">
            <button onClick={() => reset(conflict)}>Reload latest</button>
            <button
              disabled={!selected.length}
              onClick={() => {
                reset(conflict);
                patch(reapply(editable(conflict), changes, selected));
              }}
            >
              Reapply selected
            </button>
          </div>
        </div>
      )}
      <fieldset disabled={busy || !!conflict}>
        {!locked && s === 0 && (
          <div className="panel">
            <h2>Add original photos</h2>
            <Existing
              key={id}
              api={api}
              id={id}
              src={src}
              add={(image_id) =>
                attach([...src, { image_id, role: "product" }], photos)
              }
            />
            <div className="fields">
              {field(null, "name", "Product name", { maxLength: 160 })}
              {field(null, "sku", "SKU (required before review)", {
                maxLength: 64,
              })}
            </div>
            {retryFiles.length > 0 && (
              <div role="alert" className="warning">
                Upload interrupted at {retryFiles[0].file.name}.{" "}
                <button onClick={() => upload(retryFiles)}>Retry upload</button>
                <button onClick={() => setRetryFiles([])}>Cancel upload</button>
              </div>
            )}
            <label className="drop">
              <UploadSimple />
              {busy ? "Saving…" : "Drop photos or choose files"}
              <small>JPG, PNG or WebP · 10 MiB each · {src.length}/20</small>
              <input
                type="file"
                disabled={retryFiles.length > 0}
                multiple
                accept="image/png,image/jpeg,image/webp"
                onChange={(e) => {
                  upload(
                    [...e.target.files].map((file) => ({
                      file,
                      key: crypto.randomUUID(),
                    })),
                  );
                  e.target.value = "";
                }}
              />
            </label>
            <p>
              Original files may include location metadata. Setting references
              stay out of your buyer gallery.
            </p>
            <div className="grid">
              {src.map((x, i) => (
                <div key={x.image_id}>
                  <Photo className="thumb" api={api} id={x.image_id} />
                  <div className="row">
                    <select
                      aria-label="Photo role"
                      value={x.role}
                      onChange={(e) =>
                        attach(
                          src.map((y, j) =>
                            i === j ? { ...y, role: e.target.value } : y,
                          ),
                          e.target.value === "setting"
                            ? photos.filter((y) => y.image_id !== x.image_id)
                            : photos,
                        )
                      }
                    >
                      {Object.entries(roles).map(([v, l]) => (
                        <option key={v} value={v}>
                          {l}
                        </option>
                      ))}
                    </select>
                    <button
                      aria-label="Remove source"
                      onClick={() =>
                        attach(
                          src.filter((y) => y !== x),
                          photos.filter((y) => y.image_id !== x.image_id),
                        )
                      }
                    >
                      <Trash />
                    </button>
                  </div>
                </div>
              ))}
            </div>
          </div>
        )}
        {!locked && s === 1 && (
          <div className="split">
            <div>
              {preview}
              <VisualReview key={JSON.stringify(src)} sources={src} api={api}
                path={path} run={run} answer={p.facts.visual}
                onUse={useObservation}
              />
              <Assistance kind="copy" Photo={Photo} vision answer={p.facts.visual} onObservation={useObservation}
                {...{api,path,server,run,reset,busy}} dirty={dirty.current}/>
            </div>
            <div className="panel">
              <h2>Confirm product facts</h2>
              {server.legacy && <details open><summary>Previous product notes</summary><p style={{whiteSpace:"pre-wrap"}}>{server.legacy}</p></details>}
              <p>
                Enter “Unknown” when material or color is uncertain. Changes
                require photo approval again.
              </p>
              <div className="fields">
                {field("facts", "material", "Material")}
                {field("facts", "color", "Color")}
                {field("facts", "size", "Size or capacity with units")}
                {field("facts", "includes", "What’s included")}
              </div>
              {field("facts", "excludes", "Exclusions")}
              {field("facts", "notes", "Private notes · never sent to the writer")}
              <details className="interview" ref={interviewRef}>
                <summary>Optional selling details</summary>
                <p>
                  Answer what you know. Check each answer you want the writer to use.
                  Keep exclusions above. Unchecked answers stay in this workspace.
                </p>
                {Object.entries(interview).map(([key, question]) => {
                  const answer = p.facts[key]?.trim() || "";
                  return (
                    <div key={key}>
                      {field("facts", key, question, { maxLength: 240 })}
                      {answer && (
                        <label className="tick">
                          <input
                            type="checkbox"
                            checked={p.facts["approved_" + key] === answer}
                            onChange={(e) => change("facts", "approved_" + key, e.target.checked ? answer : "")}
                          />
                          Confirm {key} for writing
                        </label>
                      )}
                    </div>
                  );
                })}
              </details>
              <label className="tick">
                <input
                  type="checkbox"
                  checked={p.facts.confirmed}
                  onChange={(e) =>
                    patch({
                      facts: { ...p.facts, confirmed: e.target.checked },
                    })
                  }
                />
                I confirm these facts and contents.
              </label>
            </div>
          </div>
        )}
        {!locked && s === 2 && (
          <>
            <h2>Buyer gallery</h2>
            <p>
              Keep an unedited original as cover. Check every photo and caption
              before approval.
            </p>
            <Assistance
              kind="photo"
              Photo={Photo}
              {...{ api, path, server, run, reset, busy }}
              dirty={dirty.current}
            />
            {shopMode && <Existing api={api} id={id} src={photos} gallery add={image_id=>buy([...photos,{image_id,alt:""}])} />}
            <div className="grid">
              {photos.map((x, i) => {
                const operation = server.buyer_photos.find(
                  (y) => y.image_id === x.image_id,
                )?.operation;
                const derivative = operation && operation !== "upload";
                const approved =
                  server.buyer_photos.find(
                    (y) => y.image_id === x.image_id && y.alt === x.alt,
                  )?.review_status === "approved";
                return (
                  <div className="panel" key={x.image_id}>
                    <Photo
                      api={api}
                      id={x.image_id}
                      className="thumb"
                      alt={x.alt}
                    />
                    <h3>{i === 0 ? "Cover" : "Photo " + (i + 1)}</h3>
                    <label>
                      Alt text
                      <input
                        value={x.alt}
                        maxLength={500}
                        onChange={(e) =>
                          buy(
                            photos.map((y) =>
                              y === x ? { ...x, alt: e.target.value } : y,
                            ),
                          )
                        }
                      />
                    </label>
                    <div className="row">
                      <button
                        disabled={!x.alt.trim()}
                        className={approved ? "active" : ""}
                        onClick={() => approve(x.image_id, !approved)}
                      >
                        {approved
                          ? "Revoke approval"
                          : derivative
                            ? operation === "detail"
                              ? "Approve detail"
                              : "Approve image"
                            : "Approve original"}
                      </button>
                      {i > 0 && (
                        <button
                          disabled={i === 1 && derivative}
                          aria-label="Move earlier"
                          onClick={() => move(i, i - 1)}
                        >
                          <ArrowLeft />
                        </button>
                      )}
                      {i < photos.length - 1 && (
                        <button
                          disabled={
                            i === 0 &&
                            server.buyer_photos.some(
                              (y) =>
                                y.image_id === photos[1]?.image_id &&
                                y.operation !== "upload",
                            )
                          }
                          aria-label="Move later"
                          onClick={() => move(i, i + 1)}
                        >
                          <ArrowRight />
                        </button>
                      )}
                      <button
                        disabled={
                          i === 0 &&
                          server.buyer_photos.some(
                            (y) =>
                              y.image_id === photos[1]?.image_id &&
                              y.operation !== "upload",
                          )
                        }
                        onClick={() => buy(photos.filter((y) => y !== x))}
                      >
                        Exclude
                      </button>
                    </div>
                  </div>
                );
              })}
            </div>
            <div className="row">
              {src
                .filter(
                  (x) =>
                    x.role !== "setting" &&
                    !photos.some((y) => y.image_id === x.image_id),
                )
                .map((x) => (
                  <button
                    key={x.image_id}
                    className="mini"
                    onClick={() =>
                      buy([...photos, { image_id: x.image_id, alt: "" }])
                    }
                  >
                    <Photo api={api} id={x.image_id} />
                    Add to gallery
                  </button>
                ))}
            </div>
          </>
        )}
        {!locked && s === 3 && (
          <div className="split">
            <div>
              <div className="panel">
                <h2>Listing copy</h2>
                <Assistance
                  kind="copy"
                  {...{ api, path, server, run, reset, busy }}
                  dirty={dirty.current}
                />
                {server.copy_reconfirm && (
                  <div className="warning" role="alert">
                    Product details changed. Check your title, description and
                    tags against the current facts before confirming.
                    <p>
                      {Object.entries(reviewFacts(p.facts))
                        .filter(([k, v]) => k !== "confirmed" && v)
                        .map(([k, v]) => k + " · " + v)
                        .join(" / ")}
                    </p>
                    <button
                      onClick={() =>
                        run(async (d) => {
                          reset(
                            await api(path, "PUT", {
                              ...editable(d),
                              expected_revision: d.revision,
                              confirm_copy: true,
                            }),
                          );
                        })
                      }
                    >
                      Confirm listing copy
                    </button>
                  </div>
                )}
                {field(
                  "fields",
                  "title",
                  "Title · " + p.fields.title.length + "/140",
                  { maxLength: 140 },
                )}
                <label>
                  Description
                  <textarea
                    rows="8"
                    maxLength={20000}
                    value={p.fields.description}
                    onChange={(e) =>
                      change("fields", "description", e.target.value)
                    }
                  />
                </label>
                <label>
                  Tags · {p.fields.tags.filter((x) => x.trim()).length}/13
                  <textarea
                    rows="3"
                    value={p.fields.tags.join(",")}
                    onChange={(e) =>
                      change("fields", "tags", e.target.value.split(","))
                    }
                    onBlur={() =>
                      change(
                        "fields",
                        "tags",
                        p.fields.tags.map((x) => x.trim()).filter(Boolean),
                      )
                    }
                  />
                </label>
                <small>
                  Separate unique tags with commas, up to 20 characters each.
                </small>
              </div>
              {preview}
            </div>
            <div className="panel">
              <h2>Offer</h2>
              <div className="fields">
                {field(null, "sku", "SKU", { maxLength: 64 })}
                {field("offer", "price", "Price", { inputMode: "decimal" })}
                {select("currency", "Currency", currencies)}
                {field("offer", "quantity", "Quantity", {
                  inputMode: "numeric",
                })}
                {field("offer", "category", "Category")}
                {field("offer", "shipping", "Shipping")}
                {field("offer", "processing", "Processing time")}
                {field("offer", "returns", "Returns")}
                {field("offer", "maker", "Maker")}
                {field("offer", "made", "Made period")}
              </div>
              {select("renewal", "Renewal", ["", "Manual", "Automatic"])}
            </div>
          </div>
        )}
        {(locked || s >= 4) && (
          <div className="split">
            <div>
              {preview}
              <h2>{p.fields.title}</h2>
              <h3>
                {p.offer.currency} {p.offer.price}
              </h3>
              <p className="copy">{p.fields.description}</p>
              <div className="tags">
                {p.fields.tags.map((t) => (
                  <small key={t}>{t}</small>
                ))}
              </div>
              {!locked && (
                <button className="link" onClick={() => go(url(3))}>
                  Edit listing
                </button>
              )}
            </div>
            <div className="panel">
              <h2>
                {locked
                  ? "Saved version"
                  : s === 4
                    ? "Review listing"
                    : "Ready to export"}
              </h2>
              {Object.entries({
                SKU: p.sku,
                ...reviewFacts(p.facts),
                ...p.offer,
                photos: photos.length,
              })
                .filter(([k, v]) => v && k !== "confirmed")
                .map(([k, v]) => (
                  <div className="datum" key={k}>
                    <small>{k}</small>
                    {v}
                  </div>
                ))}
              {!locked &&
                (s === 4 ? (
                  <label className="tick">
                    <input
                      type="checkbox"
                      checked={rights}
                      onChange={(e) => T(e.target.checked)}
                    />
                    I have rights to the photos and confirm the accuracy of the
                    listing, contents and offer.
                  </label>
                ) : (
                  <>
                    <h3>Manual listing pack</h3>
                    <p>
                      listing.txt · offer.csv · manifest.json · {photos.length}{" "}
                      photos. Nothing will be published to Etsy.
                    </p>
                    <button className="primary" onClick={() => download()}>
                      <DownloadSimple />
                      {busy ? "Preparing…" : "Download ZIP"}
                    </button>
                    {retryPath && !busy && (
                      <button onClick={() => download(true)}>
                        Retry download
                      </button>
                    )}
                    {saved && (
                      <>
                        <p role="status">Download requested · {saved.name}</p>
                        <a href={saved.href} download={saved.name}>
                          Save ZIP manually
                        </a>
                        {window.showSaveFilePicker && (
                          <button
                            onClick={async () => {
                              try {
                                const file = await window.showSaveFilePicker({
                                  suggestedName: saved.name,
                                });
                                const stream = await file.createWritable();
                                await stream.write(saved.blob);
                                await stream.close();
                                N("ZIP saved");
                              } catch (e) {
                                if (e.name !== "AbortError")
                                  E("Unable to save file.");
                              }
                            }}
                          >
                            Save a copy as…
                          </button>
                        )}
                        <button className="link" onClick={() => go("/board")}>
                          Back to board
                        </button>
                      </>
                    )}
                  </>
                ))}
            </div>
          </div>
        )}
      </fieldset>
      {!locked && (
        <footer>
          <button disabled={busy} onClick={() => go(s ? url(s - 1) : "/board")}>
            <ArrowLeft />
            Back
          </button>
          {s < 5 && (
            <>
              <small>
                {error || server.issues.find((x) => x.step === step)?.message}
              </small>
              <button
                className="primary"
                disabled={busy || !!conflict || (s === 4 && !rights)}
                onClick={next}
              >
                {
                  [
                    "Continue to facts",
                    "Plan gallery",
                    "Write listing",
                    "Review listing",
                    "Continue to export",
                  ][s]
                }
                <ArrowRight />
              </button>
            </>
          )}
        </footer>
      )}
    </>
  );
}
