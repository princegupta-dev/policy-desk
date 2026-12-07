import { api, byId, element } from "./shared.js";

let register = false;
const notice = byId("notice");

function notify(message, error = false) {
  notice.textContent = message;
  notice.className = error ? "notice error" : "notice";
  notice.hidden = !message;
}

async function act(button, task) {
  button.disabled = true;
  notify("");
  try {
    await task();
  } catch (error) {
    notify(error.message, true);
  } finally {
    button.disabled = false;
  }
}

function showAuth() {
  byId("dashboard").hidden = true;
  byId("logout").hidden = true;
  byId("auth").hidden = false;
}

async function refresh() {
  let org;
  try {
    org = await api("/api/dashboard");
  } catch (error) {
    if (error.status === 401) return showAuth();
    throw error;
  }
  byId("auth").hidden = true;
  byId("dashboard").hidden = false;
  byId("logout").hidden = false;
  byId("org-name").textContent = org.name;
  byId("email").textContent = org.email;
  byId("total").textContent = org.asked;
  byId("answered").textContent = org.answered;
  byId("unanswered").textContent = org.asked - org.answered;
  byId("mode").textContent = org.llm ? "Language model connected by configuration" : "Local demo mode";
  byId("usage").textContent = org.documents.length + " / 10 PDFs";
  const url = new URL("/assistant/" + org.token, org.public_base || location.origin);
  byId("assistant-url").value = url.href;
  byId("open-chat").href = url.href;
  byId("embed-code").value = `<iframe src="${url.href}" title="Policy Desk assistant" width="100%" height="620" style="border:0"></iframe>`;
  const list = byId("documents");
  list.replaceChildren();
  if (!org.documents.length) list.append(element("li", "No PDFs uploaded yet.", "muted"));
  for (const doc of org.documents) {
    const row = element("li", "", "document");
    const details = element("div", "");
    details.append(element("strong", doc.name), element("small", doc.pages + " page(s) · " + Math.ceil(doc.bytes / 1024) + " KB", "muted"));
    const remove = element("button", "Delete", "quiet");
    remove.onclick = () => {
      if (!confirm("Delete " + doc.name + " from the knowledge base?")) return;
      act(remove, async () => {
        await api("/api/documents/" + doc.id, { method: "DELETE" });
        await refresh();
        notify("Document deleted.");
      });
    };
    row.append(details, remove);
    list.append(row);
  }
}

byId("toggle-auth").onclick = () => {
  register = !register;
  const title = register ? "Create an organization" : "Sign in";
  byId("auth-title").textContent = title;
  byId("auth-submit").textContent = title;
  byId("org-label").hidden = !register;
  byId("org").disabled = !register;
  byId("org").required = register;
  byId("password").autocomplete = register ? "new-password" : "current-password";
  byId("toggle-auth").textContent = register ? "Already registered? Sign in" : "Create an organization";
};
byId("auth-form").onsubmit = (event) => {
  event.preventDefault();
  const form = event.currentTarget;
  act(event.submitter, async () => {
    await api(register ? "/api/register" : "/api/login", { method: "POST", body: Object.fromEntries(new FormData(form)) });
    form.reset();
    await refresh();
  });
};
byId("upload").onsubmit = (event) => {
  event.preventDefault();
  const form = event.currentTarget;
  act(event.submitter, async () => {
    await api("/api/documents", { method: "POST", body: new FormData(form) });
    form.reset();
    await refresh();
    notify("PDF uploaded and indexed.");
  });
};
byId("logout").onclick = () => act(byId("logout"), async () => {
  await api("/api/logout", { method: "POST" });
  showAuth();
});
byId("rotate").onclick = () => {
  if (!confirm("Regenerate the link? Existing links and embeds will stop working.")) return;
  act(byId("rotate"), async () => {
    await api("/api/assistant/rotate", { method: "POST" });
    await refresh();
    notify("Assistant link regenerated.");
  });
};
for (const [button, field] of [["copy-url", "assistant-url"], ["copy-embed", "embed-code"]]) {
  byId(button).onclick = () => act(byId(button), async () => {
    const input = byId(field);
    input.select();
    await navigator.clipboard.writeText(input.value);
    notify("Copied.");
  });
}
refresh().catch((error) => notify(error.message, true));
