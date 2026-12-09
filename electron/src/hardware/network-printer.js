"use strict";

/**
 * Sends ESC/POS bytes to a network receipt printer over a plain TCP connection (usually port
 * 9100, confirmed in the hardware session), with Node's built-in `net` (S10 §4). No other
 * program and no native module.
 *
 * Resolves when the printer has taken every byte and the connection closed; a printer that
 * is off, unplugged or busy rejects with a short message for the cashier.
 */

const net = require("node:net");

function send({ host, port, bytes, timeoutMs = 5000, connect = net.connect }) {
  return new Promise((resolve, reject) => {
    let settled = false;
    const finish = (error) => {
      if (settled) return;
      settled = true;
      socket.destroy();
      if (error) reject(error);
      else resolve();
    };
    const socket = connect({ host, port });
    socket.setTimeout(timeoutMs, () => finish(new Error("The printer didn't answer in time. Is it on?")));
    socket.on("error", (error) =>
      finish(
        new Error(
          error.code === "ECONNREFUSED"
            ? "The printer refused the connection. Check its address and port."
            : "Can't reach the printer. Is it on, and on this network?",
        ),
      ),
    );
    socket.on("connect", () => {
      socket.end(bytes, () => finish());
    });
  });
}

module.exports = { send };
