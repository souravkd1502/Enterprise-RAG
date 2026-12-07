/* No libraries, browser token storage, or HTML interpolation of account data. */
const $ = (id) => document.getElementById(id);
let mode = "login";
let user = null;
let busy = false;
let documentTenant = null;
let documents = [];
const jobs = new Map();

function notice(message = "", error = false) {
  $("notice").textContent = message;
  $("notice").classList.toggle("error", error);
  $("notice").hidden = !message;
}

function showSignedOut() {
  user = null;
  resetDocuments();
  $("auth-view").hidden = false;
  $("workspace-view").hidden = true;
  $("auth-form").reset();
  $("retry").hidden = true;
  $("tenant-form").reset();
  $("tenant-form").hidden = true;
  $("user-name").textContent = "";
  $("user-email").textContent = "";
  $("workspace-list").replaceChildren();
  changeMode("login");
}

async function api(path, body) {
  const multipart = body instanceof FormData;
  let response;
  try {
    response = await fetch(path, {
      method: body === undefined ? "GET" : "POST",
      credentials: "same-origin",
      cache: "no-store",
      headers: {
        ...(body === undefined || multipart ? {} : { "Content-Type": "application/json" }),
        ...(/^\/api\/(documents|jobs)(\/|$)/.test(path) ? { "X-Workspace-ID": user?.tenant_id || "" } : {}),
      },
      body: body === undefined ? undefined : multipart ? body : JSON.stringify(body),
      signal: AbortSignal.timeout(multipart ? 60000 : 20000),
    });
  } catch {
    throw new Error(
      "Could not reach the app. Check your connection and try again.",
    );
  }
  const data = await response.json();
  if (!response.ok) {
    if (response.status === 401) showSignedOut();
    const error = new Error(
      data.detail || "Something went wrong. Please try again.",
    );
    error.status = response.status;
    throw error;
  }
  return data;
}

function renderWorkspaces() {
  $("tenant-form").hidden = false;
  $("user-name").textContent = user.name;
  $("user-email").textContent = user.email;
  $("workspace-count").textContent = user.workspaces.length;
  $("workspace-list").replaceChildren();
  $("empty-state").hidden = user.workspaces.length > 0;
  for (const workspace of user.workspaces) {
    const item = document.createElement("div");
    item.className = "workspace-item";
    const info = document.createElement("div");
    const name = document.createElement("p");
    name.className = "workspace-name";
    name.textContent = workspace.name;
    const role = document.createElement("p");
    role.className = "role";
    role.textContent = workspace.role === "OWNER" ? "Owner" : "Member";
    const id = document.createElement("span");
    id.className = "workspace-id";
    id.textContent = workspace.tenant_id;
    info.append(name, role, id);
    const open = document.createElement("button");
    const current = workspace.tenant_id === user.tenant_id;
    open.type = "button";
    open.textContent = current ? "✓ Active" : "Open";
    open.className = current ? "current" : "secondary";
    open.disabled = current || busy;
    if (current) open.dataset.current = "true";
    open.setAttribute(
      "aria-label",
      (current ? "Active workspace: " : "Open workspace: ") + workspace.name,
    );
    open.addEventListener("click", () =>
      perform(async () => {
        user = await api("/api/select-tenant", {
          tenant_id: workspace.tenant_id,
        });
        renderWorkspaces();
        await loadDocuments();
        notice(workspace.name + " is now your active workspace.");
      }),
    );
    item.append(info, open);
    $("workspace-list").append(item);
  }
  syncDocuments();
}

function resetDocuments() {
  documentTenant = null;
  documents = [];
  jobs.clear();
  $("documents-panel").hidden = true;
  $("document-list").replaceChildren();
  $("document-count").textContent = "0";
  $("documents-state").textContent = "Loading documents…";
  $("job-result").replaceChildren();
  $("job-result").hidden = true;
  $("upload-form").reset();
  $("job-form").reset();
}

function syncDocuments() {
  const tenant = user?.tenant_id || null;
  if (tenant !== documentTenant) resetDocuments();
  documentTenant = tenant;
  $("documents-panel").hidden = !tenant;
  $("select-workspace-note").hidden = Boolean(tenant);
  $("document-workspace").textContent = user?.workspaces.find((w) => w.tenant_id === tenant)?.name || "";
}

function textElement(tag, text, className = "") {
  const element = document.createElement(tag);
  element.textContent = text;
  element.className = className;
  return element;
}

function statusBadge(status) {
  const badge = textElement("span", status, "status-badge");
  badge.dataset.status = status;
  return badge;
}

function showJob(job) {
  jobs.set(job.document_id, job);
  $("job-id").value = job.job_id;
  $("job-result").replaceChildren(
    textElement("h3", "Ingestion job"),
    statusBadge(job.status),
    textElement("p", "Job ID: " + job.job_id),
    textElement("p", "Document ID: " + job.document_id, "muted"),
    textElement("p", "Last updated: " + new Date(job.updated_at).toLocaleString(), "muted"),
    textElement("p", job.status === "queued"
      ? "Your submission is saved. Processing will begin once the worker is available."
      : job.status === "succeeded" ? "Ingestion completed."
      : job.status === "failed" ? "Ingestion failed. Contact the workspace operator with this job ID."
      : "The document is being processed.", "muted"),
  );
  $("job-result").hidden = false;
  renderDocuments();
}

function renderDocuments() {
  $("document-count").textContent = documents.length;
  $("document-list").replaceChildren();
  $("documents-state").textContent = documents.length ? "" : "No documents yet. Upload your first PDF above.";
  for (const doc of documents) {
    const row = document.createElement("div");
    row.className = "document-row";
    const info = document.createElement("div");
    info.className = "document-info";
    info.append(
      textElement("p", doc.filename, "workspace-name"),
      textElement("p", `${(doc.size_bytes / 1024).toFixed(1)} KB · ${new Date(doc.created_at).toLocaleDateString()}`, "muted"),
      textElement("span", doc.document_id, "workspace-id"),
    );
    const job = jobs.get(doc.document_id);
    const actions = document.createElement("div");
    actions.className = "document-actions";
    const button = textElement("button", job ? "Check job" : "Submit ingestion", "secondary");
    button.type = "button";
    button.setAttribute("aria-label", `${button.textContent}: ${doc.filename}`);
    if (!job && doc.status !== "pending") button.dataset.unavailable = "true";
    button.disabled = busy || button.hasAttribute("data-unavailable");
    button.addEventListener("click", () => perform(async () => {
      button.textContent = job ? "Checking…" : "Submitting…";
      try {
        showJob(job ? await api("/api/jobs/" + job.job_id)
          : await api(`/api/documents/${doc.document_id}/ingestion`, {}));
        notice(job ? "Job status updated." : "Ingestion submission saved. Repeated submissions return the same job.");
      } finally {
        renderDocuments();
      }
    }));
    actions.append(statusBadge(job?.status || doc.status), button);
    row.append(info, actions);
    $("document-list").append(row);
  }
}

async function loadDocuments() {
  syncDocuments();
  if (!documentTenant) return;
  $("documents-state").textContent = "Loading documents…";
  try {
    documents = await api("/api/documents");
    renderDocuments();
  } catch (error) {
    $("documents-state").textContent = "Could not load documents. Use Refresh documents to try again.";
    throw error;
  }
}

async function loadSession() {
  $("retry").hidden = true;
  try {
    user = await api("/api/session");
    $("auth-view").hidden = true;
    $("workspace-view").hidden = false;
    renderWorkspaces();
    await loadDocuments();
    return true;
  } catch (error) {
    // A missing session is the normal initial state, not an error banner.
    if (error.status === 401) return false;
    $("retry").hidden = false;
    throw error;
  } finally {
    $("loading").hidden = true;
  }
}

async function perform(action) {
  if (busy) return;
  busy = true;
  notice();
  document.querySelectorAll("button").forEach((button) => {
    button.disabled = true;
  });
  document.querySelectorAll("input").forEach((input) => {
    input.disabled = true;
  });
  try {
    await action();
  } catch (error) {
    notice(error.message, true);
  } finally {
    busy = false;
    document.querySelectorAll("button").forEach((button) => {
      button.disabled = button.hasAttribute("data-current") || button.hasAttribute("data-unavailable");
    });
    document.querySelectorAll("input").forEach((input) => {
      input.disabled = false;
    });
  }
}

function changeMode(next) {
  mode = next;
  const signup = mode === "signup";
  $("auth-title").textContent = signup
    ? "Make room for your ideas."
    : "Welcome back.";
  $("auth-description").textContent = signup
    ? "Create your account, then add your first workspace."
    : "Sign in to your account and pick up where you left off.";
  $("auth-submit").textContent = signup ? "Create account" : "Sign in";
  $("name-field").hidden = !signup;
  $("name").required = signup;
  $("password").autocomplete = signup ? "new-password" : "current-password";
  $("password").value = "";
  $("password").type = "password";
  $("toggle-password").textContent = "Show";
  $("toggle-password").setAttribute("aria-pressed", "false");
  for (const tab of ["login", "signup"]) {
    $(tab + "-tab").classList.toggle("active", mode === tab);
    $(tab + "-tab").setAttribute("aria-pressed", String(mode === tab));
  }
  notice();
}

$("login-tab").addEventListener("click", () => changeMode("login"));
$("signup-tab").addEventListener("click", () => changeMode("signup"));
$("toggle-password").addEventListener("click", () => {
  const visible = $("password").type === "password";
  $("password").type = visible ? "text" : "password";
  $("toggle-password").textContent = visible ? "Hide" : "Show";
  $("toggle-password").setAttribute("aria-pressed", String(visible));
});

$("auth-form").addEventListener("submit", (event) => {
  event.preventDefault();
  const body = {
    email: $("email").value.trim(),
    password: $("password").value,
  };
  if (mode === "signup") {
    body.name = $("name").value.trim();
    if (!body.name) return notice("Please enter your name.", true);
  }
  if (
    Array.from(body.password).length < 15 ||
    Array.from(body.password).length > 128
  ) {
    return notice("Your password must contain 15–128 characters.", true);
  }
  perform(async () => {
    await api("/api/" + mode, body);
    $("auth-form").reset();
    $("auth-view").hidden = true;
    $("workspace-view").hidden = false;
    await loadSession();
  });
});

$("tenant-form").addEventListener("submit", (event) => {
  event.preventDefault();
  const name = $("workspace-name").value.trim();
  if (!name) return notice("Please enter a workspace name.", true);
  perform(async () => {
    const workspace = await api("/api/tenants", { name });
    user.workspaces.push(workspace);
    $("tenant-form").reset();
    renderWorkspaces();
    notice("Workspace created. Choose Open to make it active.");
  });
});

$("logout").addEventListener("click", () =>
  perform(async () => {
    await api("/api/logout", {});
    showSignedOut();
    notice("You have been signed out.");
  }),
);
$("retry").addEventListener("click", () => perform(loadSession));
$("refresh-documents").addEventListener("click", () => perform(loadDocuments));
$("upload-form").addEventListener("submit", (event) => {
  event.preventDefault();
  const file = $("pdf-file").files[0];
  if (!file || !file.name.toLowerCase().endsWith(".pdf")) return notice("Choose a PDF file.", true);
  if (file.size === 0 || file.size > 25 * 1024 * 1024) return notice("Choose a nonempty PDF no larger than 25 MB.", true);
  const body = new FormData();
  body.append("file", file);
  perform(async () => {
    const button = $("upload-form").querySelector("button");
    button.textContent = "Uploading…";
    try {
      const doc = await api("/api/documents", body);
      $("upload-form").reset();
      documents = [doc, ...documents.filter((d) => d.document_id !== doc.document_id)].slice(0, 100);
      renderDocuments();
      notice("PDF uploaded. Choose Submit ingestion beside the document to queue it.");
    } finally {
      button.textContent = "Upload PDF";
    }
  });
});
$("job-form").addEventListener("submit", (event) => {
  event.preventDefault();
  const id = $("job-id").value.trim();
  perform(async () => {
    $("job-result").hidden = true;
    showJob(await api("/api/jobs/" + encodeURIComponent(id)));
    notice("Job status updated.");
  });
});
perform(loadSession);
