/* Registration fails quietly on a self-signed certificate: browsers only allow it on a trusted one. */
"use strict";
if ("serviceWorker" in navigator) navigator.serviceWorker.register("/sw.js").catch(() => {});
