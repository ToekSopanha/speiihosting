// Copyright 2027 mr.loverman/ToekSopanha. SPDX-License-Identifier: 0BSD (free for any website).
// SpeiiHosting adds this to a hosted website while it serves it. It sends errors that
// happen in a visitor's browser to the same computer that hosts the site, and nowhere else.
(() => {
  const post = window.fetch && window.fetch.bind(window);
  const seen = new Set();
  const cut = (value, size) => String(value ?? "").slice(0, size);
  const words = (value) => {
    if (value instanceof Error) return `${value.name}: ${value.message}`;
    if (typeof value !== "object" || value === null) return String(value);
    try {
      return value.message ? String(value.message) : JSON.stringify(value);
    } catch {
      return String(value);
    }
  };
  const send = (message, stack) => {
    message = cut(message, 600);
    if (!post || !message.trim() || seen.size >= 20 || seen.has(message)) return;
    seen.add(message);
    const address = (stack) =>
      "/.well-known/speiihosting/error?" + new URLSearchParams({ m: message, s: stack, p: cut(location.pathname, 200) });
    let url = address(cut(stack, 1500));
    // Letters such as Khmer take nine characters each in an address.
    if (url.length > 7000) url = address("");
    if (url.length < 7800) post(url, { keepalive: true, cache: "no-store", credentials: "omit" }).catch(() => {});
  };
  addEventListener(
    "error",
    (event) => {
      const part = event.target;
      if (part && part !== window && (part.src || part.href)) {
        const file = String(part.src || part.href).split("?")[0];
        const own = file.startsWith(`${location.origin}/`);
        send(`Could not load ${own ? file.slice(location.origin.length) : file}`);
      } else {
        send(event.message, event.error?.stack || (event.filename ? `at ${event.filename}:${event.lineno}:${event.colno}` : ""));
      }
    },
    true,
  );
  addEventListener("unhandledrejection", (event) => send(words(event.reason), event.reason?.stack));
  // React, Angular and Vue catch errors themselves and print them here.
  const print = console.error;
  console.error = function (...values) {
    try {
      send(values.map(words).join(" "), values.find((value) => value?.stack)?.stack);
    } catch {}
    return print.apply(this, values);
  };
})();
