/**
 * Netlify build script: writes frontend/runtime-config.js from ROBOREQ_API_URL
 * environment variable so no backend URLs or secrets need hardcoding.
 */
const fs = require('fs');
const path = require('path');

const apiUrl = (process.env.ROBOREQ_API_URL || '').trim().replace(/\/+$/, '');
const target = path.join(__dirname, '..', 'frontend', 'runtime-config.js');

const content = `// Auto-generated at deploy time by scripts/write-config.js
window.ROBOREQ_CONFIG = {
  API_BASE_URL: ${JSON.stringify(apiUrl)}
};
`;

fs.writeFileSync(target, content, 'utf8');
console.log('Wrote frontend/runtime-config.js with API_BASE_URL =', apiUrl || '(auto-detect)');
