// JARVIS account mirror (15.1.1): keeps an account on both JARVIS servers, Tokyo and Ohio,
// so the app can switch to the other one when a server is down.
//
// The app calls the mirror on server B right after signing in on server A, with
//   { token: its session token from A, password: the account's auth key }.
// This function asks A who that token belongs to (so only the account's owner can mirror it,
// and the email always comes from A, never from the request), then creates or updates the same
// account here with the same password, and copies its profile (the encrypted key blobs, which
// this server can't open), admin flag and Pro gift. Synced items are copied by the app itself.
//
// Deployed with verify_jwt off: the caller's token is from the other server, so it is checked
// against that server below instead.

import { createClient } from "jsr:@supabase/supabase-js@2";

// Both JARVIS servers. Their publishable keys are public by design (they are in every app).
const SERVERS: Record<string, { url: string; key: string }> = {
  tokyo: { url: "https://frjrcfzrqmheuhihfpmx.supabase.co", key: "sb_publishable_HQ0QeXySV1VVSvneMB6kPw_fsq_2JmK" },
  ohio: { url: "https://uaxzwhxdeatpderxnhug.supabase.co", key: "sb_publishable_ZhQs_ijMsvxIx0-IKWXHFQ_6HW3gOk5" },
};

const cors = {
  "Access-Control-Allow-Origin": "*",
  "Access-Control-Allow-Headers": "authorization, x-client-info, apikey, content-type",
  "Access-Control-Allow-Methods": "POST, OPTIONS",
};

function reply(body: Record<string, unknown>, status = 200): Response {
  return new Response(JSON.stringify(body), { status, headers: { ...cors, "Content-Type": "application/json" } });
}

Deno.serve(async (req) => {
  if (req.method === "OPTIONS") return new Response("ok", { headers: cors });
  if (req.method !== "POST") return reply({ error: "post_only" }, 405);

  const here = (Deno.env.get("SUPABASE_URL") ?? "").replace(/\/$/, "");
  const peer = Object.values(SERVERS).find((s) => s.url !== here);
  if (!peer || !Object.values(SERVERS).some((s) => s.url === here)) {
    return reply({ error: "not_configured", message: "This server isn't one of the JARVIS servers." }, 500);
  }

  let body: Record<string, unknown>;
  try {
    body = await req.json();
  } catch {
    return reply({ error: "bad_request" }, 400);
  }
  const token = typeof body.token === "string" ? body.token : "";
  const password = typeof body.password === "string" ? body.password : "";
  if (!token || password.length < 16 || password.length > 200) {
    return reply({ error: "bad_request", message: "token and password are required." }, 400);
  }

  // Who is this? Asked of the other server, with the caller's own session there.
  const asPeer = { apikey: peer.key, Authorization: `Bearer ${token}`, "Content-Type": "application/json" };
  let peerUser: { id?: string; email?: string; email_confirmed_at?: string | null };
  try {
    const who = await fetch(`${peer.url}/auth/v1/user`, { headers: asPeer, signal: AbortSignal.timeout(15_000) });
    if (who.status === 401 || who.status === 403) {
      return reply({ error: "sign_in", message: "That sign-in isn't valid on the other server." }, 401);
    }
    if (!who.ok) return reply({ error: "peer_down", message: "The other JARVIS server didn't answer." }, 502);
    peerUser = await who.json();
  } catch {
    return reply({ error: "peer_down", message: "The other JARVIS server didn't answer." }, 502);
  }
  const email = (peerUser.email ?? "").trim().toLowerCase();
  if (!peerUser.id || !email) return reply({ error: "sign_in", message: "No account behind that sign-in." }, 401);
  if (!peerUser.email_confirmed_at) {
    return reply({ error: "verify_email", message: "Verify the email first." }, 403);
  }

  // Its profile and admin flag over there (row-level security lets the owner read them).
  let profile: Record<string, unknown> | null = null;
  let isAdmin = false;
  let gift: Record<string, unknown> | null | undefined;       // undefined: couldn't be read, so leave it
  try {
    const rows = await fetch(`${peer.url}/rest/v1/profiles?user_id=eq.${peerUser.id}&select=*`,
      { headers: asPeer, signal: AbortSignal.timeout(15_000) });
    if (rows.ok) profile = ((await rows.json()) as Record<string, unknown>[])[0] ?? null;
    const admin = await fetch(`${peer.url}/rest/v1/rpc/is_admin`,
      { method: "POST", headers: asPeer, body: "{}", signal: AbortSignal.timeout(15_000) });
    if (admin.ok) isAdmin = (await admin.json()) === true;
    const gifts = await fetch(`${peer.url}/rest/v1/pro_gifts?user_id=eq.${peerUser.id}&select=gifted_at,expires_at`,
      { headers: asPeer, signal: AbortSignal.timeout(15_000) });
    if (gifts.ok) gift = ((await gifts.json()) as Record<string, unknown>[])[0] ?? null;
  } catch {
    // the account itself still gets mirrored; the profile follows on the next sign-in
  }

  const db = createClient(here, Deno.env.get("SUPABASE_SERVICE_ROLE_KEY")!, { auth: { persistSession: false } });
  const { data: found, error: lookupError } = await db.rpc("user_id_by_email", { p_email: email });
  if (lookupError) return reply({ error: "server", message: "This server couldn't look the account up." }, 500);
  let userId = (found as string | null) ?? "";
  if (userId) {
    const { error } = await db.auth.admin.updateUserById(userId, { password, email_confirm: true });
    if (error) return reply({ error: "server", message: "Couldn't update the account here." }, 500);
  } else {
    const { data, error } = await db.auth.admin.createUser({ email, password, email_confirm: true });
    if (error || !data.user) return reply({ error: "server", message: "Couldn't create the account here." }, 500);
    userId = data.user.id;
  }

  if (profile) {
    const { error } = await db.from("profiles").upsert({
      user_id: userId,
      kdf: profile.kdf,
      wrapped_key_password: profile.wrapped_key_password,
      wrapped_key_recovery: profile.wrapped_key_recovery,
      recovery_salt: profile.recovery_salt,
      share_usage: !!profile.share_usage,
      updated_at: new Date().toISOString(),
    }, { onConflict: "user_id" });
    if (error) return reply({ error: "server", message: "Couldn't copy the profile here." }, 500);
  }
  if (isAdmin) await db.from("admins").upsert({ user_id: userId }, { onConflict: "user_id" });

  // The newest change wins, so a gift that was taken back stays taken back (see end_pro in tiers.sql).
  if (gift) {
    const { data: mine } = await db.from("pro_gifts").select("gifted_at").eq("user_id", userId).maybeSingle();
    if (!mine || new Date(String(gift.gifted_at)) > new Date(mine.gifted_at)) {
      await db.from("pro_gifts").upsert({ user_id: userId, gifted_at: gift.gifted_at, expires_at: gift.expires_at },
        { onConflict: "user_id" });
    }
  }

  return reply({ ok: true, profile: !!profile });
});
