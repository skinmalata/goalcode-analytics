'use strict';

const axios = require('axios');

let input = '';
process.stdin.setEncoding('utf8');
process.stdin.on('data', chunk => { input += chunk; });
process.stdin.on('end', async () => {
  try {
    const request = JSON.parse(input);
    const response = await axios.post(request.url, request.payload, {
      headers: request.headers,
      timeout: 20000,
      validateStatus: () => true
    });
    process.stdout.write(JSON.stringify({ status: response.status, data: response.data }));
  } catch (error) {
    process.stderr.write(String(error && error.message || 'SportyBet Axios request failed'));
    process.exitCode = 1;
  }
});
