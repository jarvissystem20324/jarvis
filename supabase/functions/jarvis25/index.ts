// JARVIS 2.5 Lite free beta gate (13 December 2026).
//
// The JARVIS app sends {messages, mode} with the user's Supabase session. This function:
//   1. checks the user is signed in with a verified email and has usage sharing on,
//   2. refuses Code and agent mode (no coding agent in the beta),
//   3. takes one of the user's requests for these 2 hours: Free 2 (4 until 15 January 2027), Pro 10,
//      decided by jarvis_tier() in supabase/tiers.sql (admins aren't counted),
//   4. asks the private Hugging Face Space and returns the answer,
//   5. gives the request back if the model couldn't answer.
// The Hugging Face token lives only here (secret JARVIS25_HF_TOKEN), never in the app.
// {"action": "status"} returns what's left without using a request.
//
// 17.0, Deep Dive (Pro): {"mode": "deepdive", "step": "plan" | "report", "dive": "<uuid>", "messages": [...]}. The
// two steps our model does in a dive have their own counter (supabase/deepdive.sql) and shorter answers.

import { createClient } from "jsr:@supabase/supabase-js@2";

const BASE_LIMIT = 2;                     // Free's requests per window, if the plan can't be read
const WINDOW_MS = 2 * 60 * 60 * 1000;     // 2 hours from the first request (matches beta_take)
const SPACE = Deno.env.get("JARVIS25_SPACE_URL") ?? "https://mgomery583-jarvis-2-5-lite-beta.hf.space";
const HF_TOKEN = Deno.env.get("JARVIS25_HF_TOKEN") ?? "";
const MAX_MESSAGES = 12;
const MAX_CHARS = 12000;
// Answer length in tokens: enough for a whole small program. The Space asks ZeroGPU for a slot that
// fits this (~12 s + tokens / 28 per s, so ~65 s), and the free GPU quota is shared by every beta user.
const ANSWER_TOKENS = 1500;
const DEEPDIVE_TOKENS: Record<string, number> = { plan: 300, report: 1200 };    // about 23 s and 55 s of GPU time
const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
// Supabase ends a function at 150 s (free plan wall clock and the request idle timeout). Give up on
// the Space well before that so there is always time to refund the request and answer the app;
// a function killed by the platform would keep the user's request without giving an answer.
const DEADLINE_MS = 135_000;
const NO_BETA_MODES = new Set(["code", "agent", "coding", "cowork"]);

const cors = {
  "Access-Control-Allow-Origin": "*",
  "Access-Control-Allow-Headers": "authorization, x-client-info, apikey, content-type",
  "Access-Control-Allow-Methods": "POST, OPTIONS",
};

function reply(body: Record<string, unknown>, status = 200): Response {
  return new Response(JSON.stringify(body), { status, headers: { ...cors, "Content-Type": "application/json" } });
}

type Message = { role: "user" | "assistant"; content: string };

function cleanMessages(raw: unknown): Message[] | null {
  if (!Array.isArray(raw)) return null;
  const kept: Message[] = [];
  for (const item of raw) {
    if (!item || typeof item !== "object") continue;
    const { role, content } = item as Record<string, unknown>;
    if ((role === "user" || role === "assistant") && typeof content === "string" && content.trim()) {
      // Keep the end: the app puts any extra context before the question, never after it.
      kept.push({ role, content: content.trim().slice(-MAX_CHARS) });
    }
  }
  const recent = kept.slice(-MAX_MESSAGES);
  while (recent.length > 1 && recent.reduce((n, m) => n + m.content.length, 0) > MAX_CHARS) recent.shift();
  while (recent.length && recent[0].role !== "user") recent.shift();
  if (!recent.length || recent[recent.length - 1].role !== "user") return null;
  return recent;
}

// Gradio's API: start a call, then read its result stream (event: complete / event: error).
async function askSpace(messages: Message[], deadline: number, tokens = ANSWER_TOKENS): Promise<string> {
  const headers = { Authorization: `Bearer ${HF_TOKEN}`, "Content-Type": "application/json" };
  const left = () => Math.max(deadline - Date.now(), 1_000);
  const start = await fetch(`${SPACE}/gradio_api/call/reply`, {
    method: "POST",
    headers,
    body: JSON.stringify({ data: [JSON.stringify(messages), tokens] }),
    signal: AbortSignal.timeout(Math.min(20_000, left())),
  });
  if (!start.ok) throw new Error(`space start ${start.status}`);
  const { event_id } = await start.json();
  if (!event_id) throw new Error("space gave no event id");
  const result = await fetch(`${SPACE}/gradio_api/call/reply/${event_id}`, {
    headers,
    signal: AbortSignal.timeout(left()),
  });
  if (!result.ok) throw new Error(`space result ${result.status}`);
  const text = await result.text();
  let event = "";
  let answer: string | null = null;
  for (const line of text.split("\n")) {
    if (line.startsWith("event:")) event = line.slice(6).trim();
    else if (line.startsWith("data:") && event === "complete") {
      const data = JSON.parse(line.slice(5).trim());
      answer = Array.isArray(data) ? String(data[0] ?? "") : String(data);
    } else if (line.startsWith("data:") && event === "error") {
      throw new Error(`space error ${line.slice(5).trim().slice(0, 200)}`);
    }
  }
  if (answer === null || !answer.trim()) throw new Error("space gave no answer");
  return answer.trim();
}

function whatWentWrong(error: unknown, deadline: number) {
  const text = String(error);
  const slow = error instanceof DOMException && error.name === "TimeoutError" && Date.now() >= deadline - 2_000;
  // The free GPU time of the day is used up (ZeroGPU quota, shared by every beta user).
  const outOfGpu = /zerogpu quota|exceeded your .*quota/i.test(text);
  const back = text.match(/try again in (\d+):(\d\d):\d\d/i);
  const wait = back ? (Number(back[1]) >= 1 ? `about ${Number(back[1])} h` : `about ${Number(back[2])} min`) : "a few hours";
  return { outOfGpu, slow, wait };
}

const DIVE_REFUSALS: Record<string, [number, string]> = {
  pro_only: [403, "Deep Dive is for JARVIS Pro accounts."],
  limit: [429, "You've used your 2 Deep Dives today."],
  bad_step: [400, "This Deep Dive can't do that step."],
};

// One of the two steps our model does in a Deep Dive. When it fails, the app lets the free models do the step.
// deno-lint-ignore no-explicit-any
async function deepDive(admin: any, userId: string, body: Record<string, unknown>, deadline: number): Promise<Response> {
  const step = String(body.step ?? ""), dive = String(body.dive ?? "");
  const messages = cleanMessages(body.messages);
  if (!DEEPDIVE_TOKENS[step] || !UUID.test(dive) || !messages) return reply({ error: "bad_request" }, 400);
  const { data, error } = await admin.rpc("deepdive_take", { p_user: userId, p_dive: dive, p_step: step });
  const taken = Array.isArray(data) ? data[0] : data;
  if (error || !taken) return reply({ error: "server", message: "Deep Dive isn't available right now." }, 500);
  if (!taken.allowed) {
    const [status, message] = DIVE_REFUSALS[taken.reason] ?? [400, "Deep Dive isn't available right now."];
    return reply({ error: taken.reason, message, remaining: taken.remaining, limit: 2 }, status);
  }
  try {
    const answer = await askSpace(messages, deadline, DEEPDIVE_TOKENS[step]);
    return reply({ reply: answer, remaining: taken.remaining, limit: 2 });
  } catch (error) {
    await admin.rpc("deepdive_refund", { p_user: userId, p_dive: dive, p_step: step });
    console.error("jarvis25 deepdive:", String(error));
    const { outOfGpu, slow } = whatWentWrong(error, deadline);
    return reply({ error: outOfGpu ? "out_of_gpu" : slow ? "too_slow" : "resting",
      message: "JARVIS 2.5 Lite couldn't do this step right now." }, 503);
  }
}

Deno.serve(async (req) => {
  const deadline = Date.now() + DEADLINE_MS;
  if (req.method === "OPTIONS") return new Response("ok", { headers: cors });
  if (req.method !== "POST") return reply({ error: "post_only" }, 405);
  if (!HF_TOKEN) return reply({ error: "not_configured", message: "The beta isn't set up yet." }, 503);

  const admin = createClient(Deno.env.get("SUPABASE_URL")!, Deno.env.get("SUPABASE_SERVICE_ROLE_KEY")!, {
    auth: { persistSession: false },
  });
  const jwt = (req.headers.get("Authorization") ?? "").replace(/^Bearer\s+/i, "");
  const { data: auth } = await admin.auth.getUser(jwt);
  const user = auth?.user;
  if (!user) return reply({ error: "sign_in", message: "Sign in to your JARVIS account to use the beta." }, 401);
  if (!user.email_confirmed_at) {
    return reply({ error: "verify_email", message: "Verify your email to use the beta." }, 403);
  }

  let body: Record<string, unknown>;
  try {
    body = await req.json();
  } catch {
    return reply({ error: "bad_request" }, 400);
  }

  const { data: adminRow } = await admin.from("admins").select("user_id").eq("user_id", user.id).maybeSingle();
  const isAdmin = !!adminRow;
  // The beta is for accounts that share usage (the user's own choice in Settings › Account).
  const { data: profile } = await admin.from("profiles").select("share_usage").eq("user_id", user.id).maybeSingle();
  if (!isAdmin && !profile?.share_usage) {
    return reply({
      error: "share_usage",
      message: "JARVIS 2.5 Lite is for accounts with usage sharing on. Turn it on in Settings › Account.",
    }, 403);
  }
  const { data: plans } = await admin.rpc("jarvis_tier", { p_user: user.id });
  const plan = Array.isArray(plans) ? plans[0] : plans;
  const LIMIT: number = plan?.chat_limit ?? BASE_LIMIT;
  const tier: string = plan?.tier ?? "free";

  if (body.action === "status") {
    if (isAdmin) return reply({ limit: LIMIT, remaining: LIMIT, resets_at: null, admin: true, tier });
    const { data: row } = await admin.from("beta_requests").select("used, window_start")
      .eq("user_id", user.id).maybeSingle();
    const ends = row ? new Date(new Date(row.window_start).getTime() + WINDOW_MS) : null;
    const active = ends !== null && ends.getTime() > Date.now();
    return reply({
      limit: LIMIT,
      remaining: active ? Math.max(LIMIT - row!.used, 0) : LIMIT,
      resets_at: active ? ends!.toISOString() : null,
      admin: false,
      tier,
    });
  }

  const mode = String(body.mode ?? "chat").toLowerCase();
  if (mode === "deepdive") return await deepDive(admin, user.id, body, deadline);
  if (NO_BETA_MODES.has(mode)) {
    return reply({ error: "no_code_mode", message: "JARVIS 2.5 Lite beta is for chat; Code mode isn't part of it." }, 403);
  }
  const messages = cleanMessages(body.messages);
  if (!messages) return reply({ error: "bad_request", message: "The last message must be yours." }, 400);

  let remaining = LIMIT;
  let resetsAt: string | null = null;
  if (!isAdmin) {
    const { data, error } = await admin.rpc("beta_take", { p_user: user.id, p_limit: LIMIT });
    const taken = Array.isArray(data) ? data[0] : data;
    if (error || !taken) return reply({ error: "server", message: "The beta counter isn't available right now." }, 500);
    resetsAt = taken.resets_at;
    if (taken.remaining === -1) {
      return reply({
        error: "limit",
        remaining: 0,
        limit: LIMIT,
        resets_at: resetsAt,
        message: `You've used your ${LIMIT} JARVIS 2.5 Lite requests. More in 2 hours.`,
      }, 429);
    }
    remaining = taken.remaining;
  }

  try {
    const answer = await askSpace(messages, deadline);
    return reply({ reply: answer, remaining, limit: LIMIT, resets_at: resetsAt, admin: isAdmin, tier });
  } catch (error) {
    if (!isAdmin) await admin.rpc("beta_refund", { p_user: user.id });
    console.error("jarvis25:", String(error));
    const { outOfGpu, slow, wait } = whatWentWrong(error, deadline);
    return reply({
      error: outOfGpu ? "out_of_gpu" : slow ? "too_slow" : "resting",
      remaining: isAdmin ? LIMIT : remaining + 1,
      resets_at: resetsAt,
      message: outOfGpu
        ? `JARVIS 2.5 Lite has used today's free GPU time. Your request wasn't counted; try again in ${wait}.`
        : slow
        ? "JARVIS 2.5 Lite took too long to answer. Your request wasn't counted; try again, or ask for something shorter."
        : "JARVIS 2.5 Lite is waking up or resting. Your request wasn't counted; try again in a few minutes.",
    }, 503);
  }
});
