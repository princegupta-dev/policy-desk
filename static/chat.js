import { api, byId, element } from "./shared.js";

const token = location.pathname.split("/").at(-1);
const messages = byId("messages");
const input = byId("question");

byId("question-form").onsubmit = async (event) => {
  event.preventDefault();
  const button = event.submitter;
  const question = input.value.trim();
  if (!question || button.disabled) return;
  input.value = "";
  button.disabled = true;
  messages.append(element("p", question, "question"));
  const reply = element("article", "Searching the knowledge base…", "reply");
  messages.append(reply);
  reply.scrollIntoView({ block: "nearest" });
  try {
    const result = await api("/api/ask", { method: "POST", body: { token, question } });
    reply.replaceChildren(element("p", result.answer));
    if (result.references.length) {
      const refs = element("ul", "", "refs");
      for (const ref of result.references) refs.append(element("li", ref.document + " · page " + ref.page));
      reply.append(refs);
    }
    if (result.decision) {
      const details = element("details", "");
      const checks = element("ul", "");
      for (const check of result.decision.checks) {
        const status = check.passed === null ? "Missing data" : check.passed ? "Passed" : "Failed";
        checks.append(element("li", check.condition + " · " + status));
      }
      details.append(element("summary", "Decision checks"), checks);
      reply.append(details);
    }
    if (result.mode === "local demo") reply.append(element("small", "Local demo mode", "muted"));
  } catch (error) {
    reply.textContent = error.message;
    reply.classList.add("error");
  } finally {
    reply.scrollIntoView({ block: "nearest" });
    button.disabled = false;
    input.focus({ preventScroll: true });
  }
};
