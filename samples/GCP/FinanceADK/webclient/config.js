// config.js — runtime settings for the Finance web client.
// The client is a static web app that talks to the Finance API purely over REST/SSE.
// Point it at the API here, or override per browser in "Connection settings" (saved
// locally), or with a link such as  index.html?api=https://finance-api.example.com
// The Docker image (webclient/Dockerfile) writes this file from $FINANCE_API_URL at start-up.
window.FINANCE_CONFIG = {
  apiBase: "http://127.0.0.1:8080",
};
