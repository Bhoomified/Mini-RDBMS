const $ = (id) => document.getElementById(id);
function setSql(value) {
  $("sql").value = value;
  $("sql").focus();
}
function render(value) {
  if (Array.isArray(value)) {
    if (!value.length) return '<p class="small">0 rows</p>';
    const cols = [...new Set(value.flatMap((x) => Object.keys(x)))];
    return (
      "<table><thead><tr>" +
      cols.map((c) => "<th>" + esc(c) + "</th>").join("") +
      "</tr></thead><tbody>" +
      value
        .map((row) => "<tr>" + cols.map((c) => "<td>" + esc(row[c]) + "</td>").join("") + "</tr>")
        .join("") +
      "</tbody></table>"
    );
  }
  if (value && typeof value === "object") {
    const steps = Array.isArray(value.pipeline)
      ? "<h3>Pipeline (logical order)</h3><ol>" +
        value.pipeline.map((s) => "<li>" + esc(s.replace(/^\d+\. /, "")) + "</li>").join("") +
        "</ol>"
      : "";
    return steps + "<pre>" + esc(JSON.stringify(value, null, 2)) + "</pre>";
  }
  return "<pre>" + esc(value) + "</pre>";
}
function esc(value) {
  return String(value ?? "NULL").replace(
    /[&<>"']/g,
    (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c],
  );
}
function renderTrace(trace) {
  $("trace").innerHTML = trace
    .map(
      (item) =>
        '<div class="schema-item"><strong>' +
        esc(item.engine) +
        " · " +
        esc(item.stage) +
        '</strong><span class="small">' +
        esc(item.detail) +
        "</span></div>",
    )
    .join("");
}
const track = $("engines");
const cards = [...track.children];
track.classList.add("walkthrough");
let revision = 0;
let session;
let activeDatabase;
const selector = $("database");
selector.onchange = async () => {
  const selected = selector.value;
  selector.value = activeDatabase;
  const create = !selected;
  const database = create ? prompt("New database name")?.trim() : selected;
  if (!database) return;

  stopPlayback();
  selector.disabled = true;
  const buttons = document.querySelectorAll("button");
  buttons.forEach(button => button.disabled = true);
  try {
    const status = await post("status");
    if (status.transaction) throw Error("Commit, End or Rollback before switching databases.");
    const next = await post(create ? "create" : "sessions", { database });
    const previous = session;
    session = next.session;
    activeDatabase = next.database;
    $("result").replaceChildren();
    $("trace").replaceChildren();
    $("status").textContent = "Ready";
    await refresh();
    await post("close", { session: previous });
  } catch (error) {
    showError(error);
  } finally {
    selector.disabled = false;
    buttons.forEach(button => button.disabled = false);
  }
};
const ready = post("sessions").then(async (data) => {
  session = data.session;
  await refresh();
  selector.disabled = false;
});
ready.catch(showError);

async function post(route, data = {}) {
  const response = await fetch("/api/" + route, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ session, ...data }),
  });
  const body = await response.json();
  if (!body.ok && !body.results) throw Error(body.error?.message || "Request failed");
  return body;
}

function showError(error) {
  $("status").textContent = "Error";
  $("result").innerHTML = "<pre>" + esc(error.message) + "</pre>";
}

async function refresh() {
  const [schema, status, databases] = await Promise.all([post("schema"), post("status"), post("databases")]);
  activeDatabase = status.database;
  selector.replaceChildren(...databases.names.map(name => new Option(name, name)), new Option("+ New database…", ""));
  selector.value = activeDatabase;
  $("connection").textContent =
    (status.transaction ? "transaction active" : "connected") + " · data/" + status.database + ".db";
  $("schema").innerHTML =
    schema.tables
      .map((t) => {
        const columns = t.columns
          .map((c) => esc(c.name + " " + c.data_type + (c.primary_key ? " PK" : "")))
          .join(" · ");
        const indexes = schema.indexes.filter((i) => i.table_name === t.name).map((i) => esc(i.name));
        return (
          '<div class="schema-item"><strong>' +
          esc(t.name) +
          '</strong><span class="small">' +
          columns +
          (indexes.length ? "<br>Indexes: " + indexes.join(", ") : "") +
          "</span></div>"
        );
      })
      .join("") || '<p class="small">No tables yet.</p>';
}

function stopPlayback() {
  revision++;
  track.querySelector(".signal")?.remove();
  cards.forEach((card) => card.classList.remove("playing"));
}

function stages(result) {
  const { plan, actual, semantic, ast, pipeline } = result.value;
  const locks = result.trace.find((step) => step.stage === "locks");
  const join = pipeline?.filter((line) => line.includes(" JOIN ")).join("\n");
  return [
    {
      engine: "E1",
      stage: "Parsing",
      detail: ast.split("\n")[0].replace("(", "") + " · semantic checks " + semantic,
    },
    { engine: "E3", stage: "Transaction locks", detail: locks?.detail || "No locks reported" },
    {
      engine: "E2",
      stage: "Optimizer",
      detail: plan
        ? [plan.access_path + (plan.index ? " via " + plan.index : ""), plan.reason, join]
            .filter(Boolean)
            .join("\n")
        : "No SELECT access plan for this statement.",
    },
    {
      engine: "E4",
      stage: "Storage",
      detail: actual
        ? "Record fetches: " + actual.record_fetches + " · Rows returned: " + actual.rows_returned
        : "Plan only · no rows fetched or modified.",
    },
  ];
}

async function playback(results, id) {
  const dot = document.createElement("span");
  dot.className = "signal";
  dot.setAttribute("aria-hidden", "true");
  track.append(dot);
  track.scrollIntoView({
    block: "center",
    behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "instant" : "smooth",
  });
  const history = [];
  for (const r of results) {
    if (!r.ok || r.statement !== "ExplainStatement") {
      history.push(...r.trace);
      continue;
    }
    for (const step of stages(r)) {
      if (id !== revision) return;
      const card = cards[Number(step.engine.slice(1)) - 1];
      cards.forEach((c) => c.classList.toggle("playing", c === card));
      dot.style.transform = "translateX(" + (card.offsetLeft + card.offsetWidth / 2) + "px)";
      history.push(step);
      renderTrace([step, ...history.slice(0, -1).reverse()]);
      await new Promise((resolve) => setTimeout(resolve, 1300));
    }
  }
  if (id === revision) {
    stopPlayback();
    renderTrace(history);
  }
}

async function submit(route, sql) {
  stopPlayback();
  const id = revision;
  $("status").textContent = "Running…";
  try {
    await ready;
    selector.disabled = true;
    const data = await post(route, { sql });
    if (revision !== id) return;
    const results = data.results || [data];
    $("status").textContent = data.ok ? "Success" : "Error";
    $("result").innerHTML = results
      .map((r, i) => {
        const label = results.length > 1 ? "<strong>" + (i + 1) + ". " + esc(r.sql) + "</strong>" : "";
        return label + (r.ok ? render(r.value) : "<pre>" + esc(r.error.message) + "</pre>");
      })
      .join("");
    $("result").scrollTop = 0;
    renderTrace(results.flatMap((r) => r.trace || []));
    await refresh();
    if (id === revision) selector.disabled = false;
    if (id === revision && results.some((r) => r.ok && r.statement === "ExplainStatement"))
      await playback(results, id);
  } catch (error) {
    if (id === revision) { selector.disabled = false; showError(error); }
  }
}
function runSql(sql = $("sql").value) {
  $("sql").value = sql;
  return submit("batch", sql);
}
function explainSql() {
  const sql = $("sql").value.trim();
  if (/^EXPLAIN\b/i.test(sql)) return runSql(sql);
  // The single-statement endpoint rejects trailing commands without executing them.
  $("sql").value = "EXPLAIN " + sql;
  return submit("plan", sql);
}
async function insertExample() {
  try {
    await ready;
    selector.disabled = true;
    const data = await post("query", { sql: "SELECT MAX(id) AS highest FROM students" });
    const id = (data.rows[0].highest ?? 0) + 1;
    if (!Number.isSafeInteger(id)) throw Error("Choose a student ID manually.");
    return runSql("INSERT INTO students VALUES (" + id + ", 'Alice', 20);");
  } catch (error) {
    selector.disabled = false;
    showError(error);
  }
}
function setupDemo() {
  return submit("demo");
}
function setupDemo2() {
  return submit("demo2");
}
window.addEventListener("pagehide", () => {
  if (session) navigator.sendBeacon("/api/close", JSON.stringify({ session }));
});
