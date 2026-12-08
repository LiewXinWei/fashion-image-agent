// Where the API lives.
//   ""                         -> same server that serves this page (running locally with uvicorn)
//   "https://api.example.com"  -> a separate API server (needed on GitHub Pages)
// The GitHub Pages workflow overwrites this file using the API_URL repository variable.
// Users can also override it on the sign-in page ("API server").
window.STUDIO_API_URL = "";
