// The Stripe Connect OAuth flow always comes back through one registered
// redirect URI (Stripe rejects any URI not listed in the Connect settings).
// The page that started the flow is remembered here so the callback page can
// send the admin back to it afterwards.

export const STRIPE_CONNECT_CALLBACK_PATH = "/billing/payments/stripe-connect/callback";
// Inside /billing so every role that can connect Stripe can land on it (BUG-5).
export const STRIPE_CONNECT_DEFAULT_RETURN_PATH = "/billing/payments/stripe";

const STORAGE_KEY = "zoiko.stripeConnect.returnTo";

// Same-origin app paths only: no "//host" or "/\host" open redirects.
function isSafeAppPath(path) {
  return typeof path === "string" && /^\/(?![/\\])/.test(path) && path !== STRIPE_CONNECT_CALLBACK_PATH;
}

export function rememberStripeConnectReturnPath(path) {
  try {
    if (isSafeAppPath(path)) sessionStorage.setItem(STORAGE_KEY, path);
  } catch {
    // Storage unavailable: the callback falls back to the default page.
  }
}

export function takeStripeConnectReturnPath() {
  let path = null;
  try {
    path = sessionStorage.getItem(STORAGE_KEY);
    sessionStorage.removeItem(STORAGE_KEY);
  } catch {
    path = null;
  }
  return isSafeAppPath(path) ? path : STRIPE_CONNECT_DEFAULT_RETURN_PATH;
}
