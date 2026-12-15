"use strict";
const $ = (id) => document.getElementById(id);
const editor = $("sql"),
  tabs = [];
let current,
  serial = 0,
  engine = "E1",
  view = "Results",
  generation = 0;
function el(tag, text, cls) {
  const node = document.createElement(tag);
  if (text != null) node.textContent = text;
  if (cls) node.className = cls;
  return node;
}
const button = (text, fn, cls) => Object.assign(el("button", text, cls), { onclick: fn });
const pre = (value) => el("pre", typeof value === "string" ? value : JSON.stringify(value, null, 2));
const report = (error) => {
  $("status").textContent = error.message || error;
  $("status").className = "error";
};
window.addEventListener("unhandledrejection", (e) => report(e.reason));
async function api(route, data = {}, tab = current) {
  const response = await fetch("/api/" + route, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ session: tab?.session, ...data }),
  });
  const body = await response.json();
  if (!body.ok && !body.results) throw Error(body.error?.message || "Request failed");
  return body;
}
function options(items, selected, fn) {
  const select = el("select");
  items.forEach((v, i) => select.add(new Option(v, i)));
  select.selectedIndex = selected;
  select.onchange = () => fn(select.selectedIndex);
  return select;
}
function nav(id, items, value, fn) {
  $(id).replaceChildren(...items.map((x) => button(x, () => fn(x), x === value ? "active" : "")));
}

// Preserve every literal and comment verbatim during formatting and highlighting.
const lex = (sql) =>
  sql.match(/'(?:''|[^'])*(?:'|$)|--[^\n]*|\/\*[\s\S]*?(?:\*\/|$)|[a-z_]\w*|\d+\.?\d*|[\s\S]/gi) || [];
const keyword =
  /^(select|from|where|and|or|not|null|is|in|between|like|distinct|as|group|order|by|having|limit|offset|left|inner|join|cross|on|insert|into|values|delete|update|set|create|drop|alter|table|index|using|begin|end|commit|rollback|explain|analyze|show|tables|describe|indexes|int|text|bool|float|primary|key|count|sum|avg|min|max|asc|desc|true|false)$/i;
function draftRow(table, action) {
  // Generate a single statement for review. Only Run sends it to the server.
  const key = table.columns.find((c) => c.primary_key);
  const literal = (c) => {
    const v = prompt(c.name + " · " + c.data_type + (c.nullable ? " (blank for NULL)" : ""));
    if (v === null) throw Error("Draft cancelled");
    if (v === "" && c.nullable) return "NULL";
    if (c.data_type === "TEXT") return "'" + v.replaceAll("'", "''") + "'";
    if (c.data_type === "BOOL" && /^(true|false)$/i.test(v)) return v.toUpperCase();
    if (c.data_type === "INT" && /^-?\d+$/.test(v)) return v;
    if (c.data_type === "FLOAT" && /^-?\d+(\.\d+)?$/.test(v)) return v;
    throw Error("Expected " + c.data_type);
  };
  try {
    if (action === "Insert")
      return fill(
        "INSERT INTO " + table.name + " VALUES (" + table.columns.map(literal).join(", ") + ");",
      );
    const where = " WHERE " + key.name + " = " + literal(key) + ";";
    if (action === "Delete") return fill("DELETE FROM " + table.name + where);
    const name = prompt("Column to update");
    const c = table.columns.find((col) => col.name === name);
    if (!c) throw Error("Unknown column");
    fill("UPDATE " + table.name + " SET " + name + " = " + literal(c) + where);
  } catch (e) {
    report(e);
  }
}
function paint() {
  $("paint").replaceChildren(
    ...lex(editor.value).map((t) =>
      el(
        "span",
        t,
        keyword.test(t)
          ? "key"
          : t.startsWith("'")
            ? "str"
            : /^\d/.test(t)
              ? "num"
              : /^(--|\/\*)/.test(t)
                ? "muted"
                : "",
      ),
    ),
    el("span", "\n"),
  );
  $("lines").textContent =
    editor.value
      .split("\n")
      .map((_, i) => i + 1)
      .join("\n") + "\n";
  $("run").textContent = editor.selectionStart === editor.selectionEnd ? "▶ Run" : "▶ Selection";
  editor.onscroll();
}
editor.onscroll = () => {
  $("paint").scrollTop = $("lines").scrollTop = editor.scrollTop;
  $("paint").scrollLeft = editor.scrollLeft;
};
editor.oninput = paint;
editor.onselect =
  editor.onclick =
  editor.onkeyup =
    () => {
      $("run").textContent = editor.selectionStart === editor.selectionEnd ? "▶ Run" : "▶ Selection";
    };
function fill(sql) {
  editor.value = sql;
  editor.focus();
  editor.setSelectionRange(0, 0);
  paint();
}
function selected() {
  const { value, selectionStart: start, selectionEnd: end } = editor;
  if (start !== end) return value.slice(start, end);
  let offset = 0,
    last = 0,
    previous = "";
  for (const t of lex(value)) {
    offset += t.length;
    if (t === ";") {
      previous = value.slice(last, offset);
      if (offset > start) return previous;
      last = offset;
    }
  }
  return value.slice(last).trim() || previous;
}
$("format").onclick = () =>
  fill(
    lex(editor.value)
      .map((t) => {
        if (!keyword.test(t)) return t;
        return (
          (/^(from|where|group|having|order|limit|values|set)$/i.test(t) ? "\n" : "") + t.toUpperCase()
        );
      })
      .join("")
      .trim(),
  );
editor.onkeydown = (e) => {
  if ((e.ctrlKey || e.metaKey) && e.key === "Enter") {
    e.preventDefault();
    run(e.shiftKey ? editor.value : selected());
  }
};
$("run").onclick = () => run(selected());
$("script").onclick = () => run(editor.value);
function explain(analyze) {
  const sql = selected();
  if (lex(sql).filter((t) => t === ";").length > 1 || lex(sql.trim().replace(/;$/, "")).includes(";"))
    return report("Select one statement");
  run((analyze ? "EXPLAIN ANALYZE " : "EXPLAIN ") + sql);
}
$("explain").onclick = () => explain(false);
$("analyze").onclick = () => explain(true);
for (const action of ["Begin", "Commit", "End", "Rollback"])
  $("tx").append(button(action, () => run(action)));
$("theme").onclick = () => {
  document.body.classList.toggle("light");
  localStorage.theme = document.body.className;
};
document.body.className = localStorage.theme || "";

function renderTabs() {
  $("tabs").replaceChildren();
  for (const t of tabs) {
    $("tabs").append(
      button(
        "Query " + t.no + (t.busy ? " …" : t.transaction ? " •" : ""),
        () => activate(t),
        t === current ? "active" : "",
      ),
      button("×", () => closeTab(t)),
    );
  }
  $("tabs").append(button("+ Tab", () => openTab(current?.database)));
  $("mode").textContent = current?.transaction ? "Transaction " + current.transaction : "Auto-commit";
  $("connection").textContent = current ? "● Connected" : "Disconnected";
}
async function openTab(database, create = false) {
  const result = await api(create ? "create" : "sessions", { database });
  const tab = { ...result, no: ++serial, sql: "SHOW TABLES;", history: [], results: [], index: 0 };
  tabs.push(tab);
  activate(tab);
}
async function closeTab(tab, force = false) {
  if (tab.busy) return report("Wait for this query to finish");
  if (!force && tab.transaction && !confirm("Roll back and close this transaction?")) return;
  await api("close", {}, tab);
  tabs.splice(tabs.indexOf(tab), 1);
  if (tab === current) activate(tabs.at(-1));
  else renderTabs();
}
function activate(t) {
  if (current) current.sql = editor.value;
  current = t;
  editor.disabled = !t;
  fill(t?.sql || "");
  renderTabs();
  refresh();
  show("Results");
}
$("database").onchange = async () => {
  const t = current,
    name = $("database").value;
  if (t?.busy || (t?.transaction && !confirm("Switch database and roll back pending writes?")))
    return refresh();
  await openTab(name);
  if (t) await closeTab(t, true);
};
$("create").onclick = () => {
  const name = prompt("New database name");
  if (name) openTab(name, true);
};
$("refresh").onclick = () => {
  refresh();
  inspect();
};
$("sample").onclick = async () => {
  const t = current;
  if (!t) return;
  const res = await api("demo2", {}, t);
  if (t !== current) return;
  $("status").textContent = res.value.created;
  refresh();
  fill(
    "SELECT d.dept_name, COUNT(s.emp_id) AS people, SUM(s.salary) AS payroll\nFROM departments d LEFT JOIN staff s ON d.dept_id = s.dept_id\nGROUP BY d.dept_name ORDER BY people DESC;",
  );
};
const valid = (name) => /^[a-z_]\w*$/i.test(name);
$("newTable").onclick = () => {
  const name = prompt("Table name");
  if (!name || !valid(name)) return;
  const columns = prompt(
    "Column definitions (review generated SQL in the editor)",
    "id INT PRIMARY KEY, name TEXT",
  );
  if (columns && !/[;'"]/g.test(columns)) fill("CREATE TABLE " + name + " (\n  " + columns + "\n);");
};
async function refresh() {
  const t = current;
  const { names } = await api("databases");
  if (t !== current) return;
  $("database").replaceChildren(new Option("Open database", ""), ...names.map((n) => new Option(n, n)));
  $("database").value = t?.database || "";
  const root = $("schema");
  if (!t) return root.replaceChildren(el("small", "Open a database to start."));
  const { tables, indexes } = await api("schema", {}, t);
  if (t !== current) return;
  const expanded = [...root.querySelectorAll("details[open]")].map((d) => d.dataset.name);
  root.replaceChildren(el("b", "Tables  ·  " + tables.length));
  if (!tables.length) root.append(el("p", "Create a table or load the company sample.", "muted"));
  for (const table of tables) {
    const name = table.name,
      d = el("details");
    d.dataset.name = name;
    d.open = expanded.includes(name);
    d.append(el("summary", name));
    for (const c of table.columns)
      d.append(
        el(
          "small",
          c.name +
            "  " +
            c.data_type +
            (c.primary_key ? " ◆ PK" : c.nullable ? " · nullable" : " · required"),
        ),
      );
    for (const i of indexes.filter((i) => i.table_name === name)) {
      d.append(
        button(
          i.name + " · " + i.index_type + " (" + i.column_name + ")",
          () => fill("DROP INDEX " + i.name + ";"),
          "link",
        ),
      );
    }
    d.append(
      button(
        "Browse",
        () => {
          fill("SELECT * FROM " + name + ";");
          run(editor.value);
        },
        "link",
      ),
      button("+ Index", () => {
        const col = prompt("Indexed column", table.columns[0].name);
        if (table.columns.some((c) => c.name === col))
          fill("CREATE INDEX ix_" + name + "_" + col + " ON " + name + " (" + col + ") USING BTREE;");
      }),
      button("Drop…", () => fill("DROP TABLE " + name + ";"), "error"),
    );
    for (const action of table.columns.some((c) => c.primary_key)
      ? ["Insert", "Update", "Delete"]
      : ["Insert"]) {
      d.append(button(action + "…", () => draftRow(table, action)));
    }
    root.append(d);
  }
}
window.addEventListener("pagehide", () =>
  tabs.forEach((t) => navigator.sendBeacon("/api/close", JSON.stringify({ session: t.session }))),
);

async function run(sql) {
  const t = current;
  if (!t || t.busy) return;
  t.busy = true;
  renderTabs();
  $("status").className = "";
  $("status").textContent = "Running…";
  try {
    const data = await api("batch", { sql }, t);
    t.results = data.results;
    t.index = t.results.length - 1;
    t.transaction = data.transaction;
    t.history.unshift(...data.results.map((r) => r.sql).reverse());
    if (current === t) {
      const last = t.results[t.index];
      $("status").textContent =
        data.completed + " completed" + (data.ok ? "" : " · stopped at statement " + (t.index + 1));
      if (last.value?.plan) engine = "E2";
      show(last.value?.plan ? "Plan" : "Results");
      refresh();
    }
  } catch (e) {
    report(e);
  } finally {
    t.busy = false;
    renderTabs();
  }
}
function grid(root, cols, rows) {
  let page = 0,
    ascending = true,
    key = null;
  const table = el("table"),
    filter = el("input"),
    counter = el("small");
  filter.placeholder = "Filter locally";
  filter.oninput = () => {
    page = 0;
    draw();
  };
  function data() {
    const q = filter.value.toLowerCase();
    const list = rows.filter((r) =>
      cols.some((c) =>
        String(r[c] ?? "NULL")
          .toLowerCase()
          .includes(q),
      ),
    );
    if (key)
      list.sort(
        (a, b) =>
          (ascending ? 1 : -1) *
          String(a[key] ?? "").localeCompare(String(b[key] ?? ""), undefined, { numeric: true }),
      );
    return list;
  }
  function exportText(sep) {
    return [cols, ...data().map((r) => cols.map((c) => r[c] ?? "NULL"))]
      .map((row) => row.map((v) => '"' + String(v).replaceAll('"', '""') + '"').join(sep))
      .join("\r\n");
  }
  function draw() {
    const list = data(),
      head = el("tr");
    for (const c of cols) {
      const cell = el("th", c + (key === c ? (ascending ? " ↑" : " ↓") : ""));
      cell.title = "Sort displayed rows locally";
      cell.onclick = () => {
        ascending = c !== key || !ascending;
        key = c;
        page = 0;
        draw();
      };
      head.append(cell);
    }
    table.replaceChildren(head);
    for (const r of list.slice(page * 50, page * 50 + 50)) {
      const tr = el("tr");
      for (const c of cols) tr.append(el("td", r[c] ?? "NULL", r[c] == null ? "muted" : ""));
      table.append(tr);
    }
    counter.textContent =
      list.length + " rows · " + (page + 1) + "/" + Math.max(1, Math.ceil(list.length / 50));
  }
  const bar = el("div", null, "bar");
  bar.append(
    filter,
    counter,
    button("‹", () => {
      if (page) {
        page--;
        draw();
      }
    }),
    button("›", () => {
      if ((page + 1) * 50 < data().length) {
        page++;
        draw();
      }
    }),
    el("i"),
    button("Copy", () => navigator.clipboard.writeText(exportText("\t"))),
    button("CSV", () => {
      const a = el("a");
      a.href = URL.createObjectURL(new Blob([exportText(",")], { type: "text/csv" }));
      a.download = "results.csv";
      a.click();
      setTimeout(() => URL.revokeObjectURL(a.href), 1000);
    }),
  );
  root.append(bar, table);
  draw();
}
const result = () => current?.results[current.index];
function show(next) {
  view = next;
  nav("views", ["Results", "Messages", "Plan", "Trace", "History"], view, show);
  const root = $("output"),
    summary = $("summary"),
    r = result(),
    t = current;
  root.replaceChildren();
  summary.replaceChildren();
  root.className = "pad";
  inspect();
  if (!t) return;
  if (r) {
    summary.append(
      options(
        t.results.map((x, i) => i + 1 + " · " + x.sql.slice(0, 24)),
        t.index,
        (i) => {
          t.index = i;
          show(view);
        },
      ),
      el("i"),
      el("span", (r.metrics.access_path || "") + "  " + r.metrics.duration_ms.toFixed(3) + " ms"),
    );
  }
  if (view === "History") {
    for (const sql of t.history)
      root.append(
        button(sql.slice(0, 90), () => fill(sql)),
        el("br"),
      );
    return;
  }
  if (!r) {
    root.append(el("span", "Run SQL to see results here.", "muted"));
    return;
  }
  if (view === "Messages") {
    for (const [i, x] of t.results.entries())
      root.append(
        el(
          "div",
          i +
            1 +
            " · " +
            x.sql +
            " → " +
            (x.error?.message ??
              (x.affected != null ? x.affected + " affected" : x.rows.length + " rows")),
          x.ok ? "" : "error",
        ),
      );
  } else if (view === "Trace") root.append(pre(r.trace));
  else if (!r.ok) root.append(el("div", r.error.category + " · " + r.error.message, "error"));
  else if (view === "Plan") plan(root, r);
  else if (Array.isArray(r.value)) {
    root.className = "";
    grid(root, r.columns, r.rows);
  } else root.append(pre(r.value));
}
function plan(root, r) {
  const steps =
    r.value?.pipeline ||
    r.metrics.operators?.map(
      (o) => o.operator + "  " + o.inputs.join(" + ") + " → " + o.output + "  " + o.detail,
    ) ||
    [];
  const m = r.value?.plan || r.metrics;
  const actual = r.value?.actual || r.metrics;
  root.append(el("h3", m.access_path || r.statement), el("p", m.reason || ""));
  const stats = el("div", null, "stats");
  for (const [label, value] of [
    ["Index", m.index],
    ["Estimated candidates", m.estimated_candidates],
    ["Actual candidates", actual.actual_candidates],
    ["Rows examined", actual.rows_examined],
    ["Record fetches", actual.record_fetches],
    ["Rows returned", actual.rows_returned],
    ["Statement time", actual.duration_ms?.toFixed(3) + " ms"],
  ]) {
    stats.append(el("small", label), el("span", value ?? "—"));
  }
  root.append(stats, el("h3", "Operator pipeline"));

  steps.forEach((s, i) => root.append(el("div", (i ? "↳ " : "") + s, "step")));
  if (r.value?.actual)
    for (const op of actual.operators)
      root.append(el("div", op.operator + "  " + op.inputs.join(" + ") + " → " + op.output, "step"));
}

async function inspect(next = engine) {
  engine = next;
  const token = ++generation,
    root = $("details"),
    r = result();
  nav("engines", ["E1", "E2", "E3", "E4", "Indexes"], engine, inspect);
  const oldScroll = root.scrollTop;
  root.replaceChildren(
    el(
      "b",
      {
        E1: "SQL parser",
        E2: "Query planner",
        E3: "Transactions",
        E4: "Physical storage",
        Indexes: "Index explorer",
      }[engine],
    ),
  );
  if (!current) return;
  if (engine === "E1") {
    if (!r)
      return root.append(el("p", "Run a statement to inspect tokens and its syntax tree.", "muted"));
    root.append(pre(r.sql));
    for (const step of r.trace.filter((s) => s.engine === "E1" && s.stage !== "sql"))
      root.append(el("h3", step.stage), pre(step.detail));
    return;
  }
  if (engine === "E2")
    return r ? plan(root, r) : root.append(el("p", "Run or explain a SELECT.", "muted"));
  try {
    const d = await api({ E3: "transactions", E4: "storage", Indexes: "indexes" }[engine]);
    if (token !== generation) return;
    if (engine === "E3") {
      root.append(
        el("h3", d.transaction ? "Transaction " + d.transaction : "Idle"),
        pre(d.active),
        el("h3", "Locks"),
        pre(d.locks),
        el("h3", "Wait-for graph"),
      );
      for (const [a, bs] of Object.entries(d.waits))
        root.append(
          el("div", "T" + a + " → " + bs.map((b) => "T" + b).join(", ") + " on " + d.waiting[a], "step"),
        );
      if (!Object.keys(d.waits).length) root.append(el("p", "No waiting sessions"));
      if (d.deadlock) root.append(el("h3", "Last deadlock"), pre(d.deadlock));
      root.append(
        el("h3", "Events"),
        pre(
          d.events
            .slice()
            .reverse()
            .map(([id, event]) => "T" + id + " · " + event)
            .join("\n"),
        ),
      );
    } else if (engine === "Indexes") {
      if (!d.indexes.length) root.append(el("p", "No indexes defined."));
      for (const i of d.indexes) {
        root.append(
          el("h3", i.name + " · " + i.index_type),
          el("p", i.table_name + "." + i.column_name),
        );
        for (const n of i.nodes) {
          const text =
            i.index_type === "HASH"
              ? JSON.stringify(n.key) + " → RID " + n.records.join(", ")
              : "#" +
                n.node +
                " " +
                (n.children ? "Branch" : "Leaf") +
                "  " +
                JSON.stringify(n.keys) +
                "\n" +
                (n.children
                  ? "↳ " + n.children.map((x) => "#" + x).join("  ")
                  : "RIDs " + JSON.stringify(n.records) + (n.next != null ? " → #" + n.next : ""));
          root.append(el("div", text, "step"));
        }
      }
    } else {
      root.append(el("p", d.file_bytes + " bytes · " + d.physical_pages + " physical pages"));
      const pages = [];
      for (const [name, heap] of Object.entries(d.tables)) {
        root.append(
          el("h3", name + " · " + heap.heap_pages + " heap pages · " + heap.records + " rows"),
        );
        heap.pages.forEach((p) => pages.push([name + " / Page " + p.page_id, p]));
      }
      const body = el("div");
      function draw(i) {
        const p = pages[i][1],
          bar = el("div", null, "track");
        for (const size of [
          p.header_bytes + p.directory_bytes,
          p.free_bytes,
          d.page_size - p.free_end,
        ]) {
          const part = el("span");
          part.style.width = (100 * size) / d.page_size + "%";
          part.title = size + " bytes";
          bar.append(part);
        }
        body.replaceChildren(
          bar,
          el("small", "Header + directory / free / records"),
          pre({ ...p, slots: undefined }),
          el("h3", "Slot · RID · offset · bytes"),
          pre(
            p.slots
              .map((s) => [s.slot, s.rid ?? "deleted", s.offset, s.length].join("   ·   "))
              .join("\n"),
          ),
        );
      }
      if (pages.length) {
        root.append(
          options(
            pages.map((p) => p[0]),
            0,
            draw,
          ),
          body,
        );
        draw(0);
      }
      root.append(el("h3", "Write-ahead log"), pre(d.wal));
    }
    if (engine === "E3") root.scrollTop = oldScroll;
  } catch (e) {
    if (token === generation) root.append(el("p", e.message, "error"));
  }
}
$("reload").onclick = () => inspect();
setInterval(() => {
  if (engine === "E3" && !document.hidden) inspect();
}, 1200);
$("bench").onclick = async () => {
  const size = Number(prompt("Rows in isolated benchmark (10–10000)", "1000"));
  if (!size) return;
  $("status").textContent = "Measuring…";
  const { results } = await api("benchmark", { size });
  show("Results");
  $("output").replaceChildren();
  $("summary").textContent = size + " rows · median of 5 runs · results verified · build time separate";
  grid($("output"), Object.keys(results[0]), results);
  $("status").textContent = "Benchmark complete";
};
$("lab").onclick = async () => {
  const { results } = await api("lab");
  show("Messages");
  $("summary").textContent = "Two sessions · isolated in-memory database";
  $("output").replaceChildren(
    el("b", "Waiting"),
    pre(results.waiting),
    el("div", results.error, "error"),
    pre(results.resolved),
  );
};
openTab();
