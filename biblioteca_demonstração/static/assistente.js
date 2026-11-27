(() => {
  const launcher = document.getElementById("reading-launcher");
  if (!launcher) return;
  let chat = document.getElementById("reading-chat");
  let loading = false;

  const setOpen = (open) => {
    if (!chat) return;
    chat.hidden = !open;
    launcher.hidden = open;
    launcher.setAttribute("aria-expanded", String(open));
    if (open) {
      chat.querySelector("textarea")?.focus({ preventScroll: true });
      const history = chat.querySelector(".reading-conversation");
      if (history) history.scrollTop = history.scrollHeight;
    } else launcher.focus({ preventScroll: true });
  };

  const initializeChat = () => {
    if (!chat || chat.dataset.initialized) return;
    chat.dataset.initialized = "true";
    const form = document.getElementById("reading-form");
    const button = document.getElementById("reading-submit");
    const input = form?.querySelector("textarea");
    const conversation = document.getElementById("reading-conversation");
    const messages = document.getElementById("reading-messages");
    const status = document.getElementById("reading-status");
    const errors = document.getElementById("reading-errors");
    const menu = document.querySelector(".reading-menu");
    const resetForm = document.getElementById("reading-reset-form");
    const resetButton = document.querySelector("#reading-reset-form button");
    if (!form || !button || !input || !conversation || !messages || !status || !errors) return;

    let busy = false;
    const resizeInput = () => {
      input.style.height = "auto";
      input.style.height = `${Math.min(Math.max(input.scrollHeight, 46), 132)}px`;
      button.disabled = busy || !input.value.trim();
    };
    const scrollToLatest = () => { conversation.scrollTop = conversation.scrollHeight; };
    const setBusy = (value) => {
      busy = value;
      status.hidden = !value;
      if (value) form.setAttribute("aria-busy", "true");
      else form.removeAttribute("aria-busy");
      if (resetButton) resetButton.disabled = value;
      resizeInput();
    };

    input.addEventListener("input", resizeInput);
    document.getElementById("reading-minimize")?.addEventListener("click", () => setOpen(false));
    input.addEventListener("keydown", (event) => {
      if (event.key === "Enter" && !event.shiftKey && !event.isComposing) {
        event.preventDefault();
        if (!busy && input.value.trim()) form.requestSubmit();
      }
    });
    document.addEventListener("click", (event) => {
      if (menu?.open && !menu.contains(event.target)) menu.open = false;
    });
    document.addEventListener("keydown", (event) => {
      if (event.key === "Escape" && menu?.open) {
        menu.open = false;
        menu.querySelector("summary").focus();
      } else if (event.key === "Escape" && !chat.hidden) {
        setOpen(false);
      }
    });

    if (window.fetch) form.addEventListener("submit", async (event) => {
      event.preventDefault();
      if (busy || !input.value.trim() || !form.reportValidity()) return;
      const outgoingText = input.value;
      const data = new FormData(form);
      const outgoing = document.createElement("article");
      outgoing.className = "reading-message reading-user";
      const label = document.createElement("span");
      label.className = "reading-sr-only";
      label.textContent = "Você: ";
      const text = document.createElement("p");
      text.className = "reading-text";
      text.textContent = outgoingText;
      outgoing.append(label, text);
      messages.append(outgoing);
      errors.replaceChildren();
      input.value = "";
      if (menu) menu.open = false;
      setBusy(true);
      scrollToLatest();

      const restoreDraft = () => {
        if (!input.value) {
          outgoing.remove();
          input.value = outgoingText;
        } else {
          const failed = document.createElement("span");
          failed.className = "reading-delivery-error";
          failed.textContent = "Não enviada";
          outgoing.append(failed);
        }
      };
      try {
        const response = await fetch(form.action || window.location.href, {
          method: "POST", body: data, credentials: "same-origin",
        });
        if (!response.ok) throw new Error("Não foi possível enviar. Tente novamente.");
        const html = new DOMParser().parseFromString(await response.text(), "text/html");
        const updatedMessages = html.getElementById("reading-messages");
        const updatedErrors = html.getElementById("reading-errors");
        if (!updatedMessages || !updatedErrors) {
          throw new Error("Sua sessão pode ter expirado. Atualize a página e entre novamente.");
        }
        if (updatedErrors.textContent.trim()) {
          restoreDraft();
          errors.replaceChildren(...updatedErrors.childNodes);
        } else {
          messages.replaceChildren(...updatedMessages.childNodes);
        }
      } catch (error) {
        restoreDraft();
        const message = document.createElement("p");
        message.textContent = error instanceof TypeError
          ? "Não foi possível conectar. Confira sua conexão e tente novamente."
          : error.message || "Não foi possível enviar. Tente novamente.";
        errors.replaceChildren(message);
      } finally {
        setBusy(false);
        scrollToLatest();
      }
    });

    if (window.fetch && resetForm) resetForm.addEventListener("submit", async (event) => {
      event.preventDefault();
      if (busy) return;
      const data = new FormData(resetForm);
      data.set("acao", "limpar");
      if (menu) menu.open = false;
      setBusy(true);
      try {
        const response = await fetch(resetForm.action, {
          method: "POST", body: data, credentials: "same-origin",
        });
        if (!response.ok) throw new Error();
        const html = new DOMParser().parseFromString(await response.text(), "text/html");
        const updatedMessages = html.getElementById("reading-messages");
        if (!updatedMessages) throw new Error();
        messages.replaceChildren(...updatedMessages.childNodes);
        input.value = "";
        errors.replaceChildren();
        input.focus({ preventScroll: true });
      } catch {
        const message = document.createElement("p");
        message.textContent = "Não foi possível iniciar outra conversa. Tente novamente.";
        errors.replaceChildren(message);
      } finally {
        setBusy(false);
        scrollToLatest();
      }
    });

    window.addEventListener("pageshow", () => { setBusy(false); scrollToLatest(); });
    resizeInput();
    scrollToLatest();
  };

  const openChat = async () => {
    if (chat) { setOpen(true); return; }
    if (loading) return;
    if (!window.fetch) { window.location.href = launcher.dataset.readingUrl; return; }
    loading = true;
    launcher.disabled = true;
    launcher.setAttribute("aria-busy", "true");
    document.getElementById("reading-load-error")?.remove();
    try {
      const response = await fetch(launcher.dataset.readingUrl, { credentials: "same-origin" });
      if (!response.ok) throw new Error();
      const html = new DOMParser().parseFromString(await response.text(), "text/html");
      chat = html.getElementById("reading-chat");
      if (!chat) throw new Error();
      document.body.append(chat);
      initializeChat();
      setOpen(true);
    } catch {
      const error = document.createElement("p");
      error.id = "reading-load-error";
      error.className = "reading-load-error";
      error.setAttribute("role", "alert");
      error.textContent = "Não foi possível abrir a conversa. Tente novamente.";
      document.body.append(error);
    } finally {
      loading = false;
      launcher.disabled = false;
      launcher.removeAttribute("aria-busy");
    }
  };

  launcher.addEventListener("click", openChat);
  document.querySelectorAll("[data-open-reading-chat]").forEach((link) => {
    link.addEventListener("click", (event) => {
      if (event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
      event.preventDefault();
      openChat();
    });
  });
  const fitViewport = () => {
    const viewport = window.visualViewport;
    const height = viewport?.height || window.innerHeight;
    const offset = Math.max(0, window.innerHeight - height - (viewport?.offsetTop || 0));
    document.documentElement.style.setProperty("--reading-viewport-height", `${height}px`);
    document.documentElement.style.setProperty("--reading-keyboard-offset", `${offset}px`);
  };
  window.visualViewport?.addEventListener("resize", fitViewport);
  window.addEventListener("resize", fitViewport);
  fitViewport();
  if (chat) {
    initializeChat();
    setOpen(true);
  }
})();
