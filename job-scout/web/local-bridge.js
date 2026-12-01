/* Connects the board page to the local Python server (server.py).
   It provides window.claude.use("db" | "assets" | "downloads") so the page works the same
   way it does as a hosted artifact, but everything is stored on your own computer. */
(function () {
  const POLL_MS = 3000;
  const listeners = new Set();

  async function api(path, opts) {
    const r = await fetch(path, opts);
    if (!r.ok) {
      const e = new Error("HTTP " + r.status);
      e.code = r.status === 413 ? "too_large" : r.status === 415 ? "unsupported_type" : r.status === 404 ? "not_found" : "http";
      throw e;
    }
    return r.json();
  }
  const refreshAll = () => listeners.forEach(fn => fn());

  function collection(name) {
    const base = "/api/collections/" + encodeURIComponent(name);
    return {
      onSnapshot(cb, onErr) {
        let lastRev = null, timer = null, stopped = false, loaded = false;
        async function tick() {
          clearTimeout(timer);
          if (stopped) return;
          try {
            const r = await api(base);
            loaded = true;
            if (r.rev !== lastRev) {
              lastRev = r.rev;
              cb({ docs: r.docs.map(d => ({ id: d.id, data: () => d.data })) });
            }
          } catch (e) { if (!loaded && onErr) onErr(e); }
          timer = setTimeout(tick, POLL_MS);
        }
        listeners.add(tick);
        tick();
        return () => { stopped = true; listeners.delete(tick); clearTimeout(timer); };
      },
      doc(id) {
        const url = base + "/" + encodeURIComponent(id);
        const send = method => async data => {
          const r = await api(url, { method, headers: { "Content-Type": "application/json" }, body: JSON.stringify(data) });
          refreshAll();
          return r;
        };
        return { set: send("PUT"), update: send("PATCH") };
      },
    };
  }

  const db = { collection };
  const assets = {
    upload: (file, { type }) => api("/api/assets", {
      method: "POST", headers: { "Content-Type": type, "X-Filename": encodeURIComponent(file.name) }, body: file,
    }),
    delete: id => api("/api/assets/" + encodeURIComponent(id), { method: "DELETE" }),
  };
  const downloads = {
    async save({ filename, data }) {
      const blob = data instanceof Blob ? data : new Blob([data], { type: "text/csv;charset=utf-8" });
      const a = document.createElement("a");
      a.href = URL.createObjectURL(blob);
      a.download = filename;
      document.body.appendChild(a);
      a.click();
      a.remove();
      setTimeout(() => URL.revokeObjectURL(a.href), 5000);
    },
  };

  const settings = fetch("/api/settings").then(r => (r.ok ? r.json() : null)).catch(() => null);
  window.jobScoutSettings = settings;
  window.claude = {
    async use(name) {
      const ok = await settings; // null means the server isn't reachable
      if (!ok) return null;
      return { db, assets, downloads }[name] || null;
    },
  };
})();
