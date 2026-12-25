// The JARVIS engine: the coding models behind the coding agent (25 December 2026).
//
// The app sends one {prompt, kind: "plan" | "file"} per plan or file with the user's Supabase session. This function:
//   1. checks the user is signed in with a verified email and has usage sharing on,
//   2. asks jarvis_tier() what the account gets: Free → a coding model on Cloudflare,
//      Pro → JARVIS 2.5 Coder (and the Free model until that one is switched on),
//   3. sets aside tokens from today's allowance (admins aren't counted),
//   4. asks Cloudflare, or that model's private Hugging Face Space, and returns the answer,
//   5. counts only what was really written; a failed or cut-off answer costs nothing.
// Every refusal has an "error" code. The app then uses the normal free models, so nobody is blocked.
// {"action": "status"} returns the plan and what's left without using anything.
// Secrets: CF_ACCOUNT_ID and CF_AI_TOKEN (Workers AI) for Free, JARVIS25_HF_TOKEN for Pro. CODER_PRO_URL can
// point Pro at another Space; "off" switches it off.
// Our own fine-tune on Cloudflare: upload it there, then set CODER_FREE_LORA to its name and CODER_FREE_NAME to
// what it's called. Until then the answer says it's Qwen, because it is.

import { createClient } from "jsr:@supabase/supabase-js@2";

const HF_TOKEN = Deno.env.get("JARVIS25_HF_TOKEN") ?? "";
const PRO_URL = Deno.env.get("CODER_PRO_URL") ?? "https://mgomery583-jarvis-2-5-coder.hf.space";
const CF_ACCOUNT = Deno.env.get("CF_ACCOUNT_ID") ?? "";
const CF_TOKEN = Deno.env.get("CF_AI_TOKEN") ?? "";
const CF_MODEL = "@cf/qwen/qwen2.5-coder-32b-instruct";
const CF_LORA = Deno.env.get("CODER_FREE_LORA") ?? "";
const CF_SYSTEM = "You are the coding agent inside the JARVIS desktop app. " +
  "Give exactly what is asked for, in exactly the format asked for.";
type Model = { name: string; ready: boolean; fileTokens: number;
               ask: (prompt: string, tokens: number, deadline: number) => Promise<Answer> };
const MODELS: Record<"free" | "pro", Model> = {
  free: { name: Deno.env.get("CODER_FREE_NAME") ?? "Qwen2.5 Coder on Cloudflare", ready: !!(CF_ACCOUNT && CF_TOKEN),
          fileTokens: 4_000, ask: askCloudflare },
  pro: { name: "JARVIS 2.5 Coder", ready: PRO_URL.startsWith("https://") && !!HF_TOKEN, fileTokens: 4_000,
         ask: (prompt, tokens, deadline) => askSpace(PRO_URL, prompt, tokens, deadline) },
};
const MAX_PROMPT = 24_000;        // characters: about 8,000 tokens, what the models were trained to read
// The free GPU time only starts an answer when all the time it might need is left, so a plan asks for less.
const PLAN_TOKENS = 1_200;        // a file may use the model's fileTokens; longer ones go to the normal models
// Supabase ends a function at 150 s; stop before that so there is time to give the tokens back.
const DEADLINE_MS = 135_000;

const cors = {
  "Access-Control-Allow-Origin": "*",
  "Access-Control-Allow-Headers": "authorization, x-client-info, apikey, content-type",
  "Access-Control-Allow-Methods": "POST, OPTIONS",
};

function reply(body: Record<string, unknown>, status = 200): Response {
  return new Response(JSON.stringify(body), { status, headers: { ...cors, "Content-Type": "application/json" } });
}

type Answer = { text: string; tokens: number; finished: boolean };

async function askCloudflare(prompt: string, tokens: number, deadline: number): Promise<Answer> {
  const result = await fetch(`https://api.cloudflare.com/client/v4/accounts/${CF_ACCOUNT}/ai/v1/chat/completions`, {
    method: "POST",
    headers: { Authorization: `Bearer ${CF_TOKEN}`, "Content-Type": "application/json" },
    body: JSON.stringify({
      model: CF_MODEL, max_tokens: tokens, temperature: 0.2, ...(CF_LORA ? { lora: CF_LORA } : {}),
      messages: [{ role: "system", content: CF_SYSTEM }, { role: "user", content: prompt }],
    }),
    signal: AbortSignal.timeout(Math.max(deadline - Date.now(), 1_000)),
  });
  if (!result.ok) throw new Error(`cloudflare ${result.status} ${(await result.text()).slice(0, 200)}`);
  const data = await result.json();
  const choice = data?.choices?.[0];
  const text = choice?.message?.content;
  if (typeof text !== "string" || !text.trim()) throw new Error("cloudflare gave no answer");
  return { text: text.trim(), finished: choice.finish_reason === "stop",
           tokens: Math.max(Number(data?.usage?.completion_tokens) || Math.ceil(text.length / 3), 1) };
}

// Gradio's API: start a call, then read its result stream (event: complete / event: error).
async function askSpace(url: string, prompt: string, tokens: number, deadline: number): Promise<Answer> {
  const headers = { Authorization: `Bearer ${HF_TOKEN}`, "Content-Type": "application/json" };
  const left = () => Math.max(deadline - Date.now(), 1_000);
  const start = await fetch(`${url}/gradio_api/call/code`, {
    method: "POST",
    headers,
    body: JSON.stringify({ data: [prompt, tokens] }),
    signal: AbortSignal.timeout(Math.min(20_000, left())),
  });
  if (!start.ok) throw new Error(`space start ${start.status}`);
  const { event_id } = await start.json();
  if (!event_id) throw new Error("space gave no event id");
  const result = await fetch(`${url}/gradio_api/call/code/${event_id}`, {
    headers,
    signal: AbortSignal.timeout(left()),
  });
  if (!result.ok) throw new Error(`space result ${result.status}`);
  let event = "";
  for (const line of (await result.text()).split("\n")) {
    if (line.startsWith("event:")) event = line.slice(6).trim();
    else if (line.startsWith("data:") && event === "error") {
      throw new Error(`space error ${line.slice(5).trim().slice(0, 200)}`);
    } else if (line.startsWith("data:") && event === "complete") {
      const data = JSON.parse(line.slice(5).trim());
      const answer = JSON.parse(String(Array.isArray(data) ? data[0] : data)) as Answer;
      if (typeof answer.text !== "string" || !answer.text.trim()) throw new Error("space gave no answer");
      return { text: answer.text.trim(), tokens: Math.max(Number(answer.tokens) || 0, 1), finished: answer.finished === true };
    }
  }
  throw new Error("space gave no answer");
}

function tomorrow(): string {
  const now = new Date();
  return new Date(Date.UTC(now.getUTCFullYear(), now.getUTCMonth(), now.getUTCDate() + 1)).toISOString();
}

Deno.serve(async (req) => {
  const deadline = Date.now() + DEADLINE_MS;
  if (req.method === "OPTIONS") return new Response("ok", { headers: cors });
  if (req.method !== "POST") return reply({ error: "post_only" }, 405);

  const db = createClient(Deno.env.get("SUPABASE_URL")!, Deno.env.get("SUPABASE_SERVICE_ROLE_KEY")!, {
    auth: { persistSession: false },
  });
  const jwt = (req.headers.get("Authorization") ?? "").replace(/^Bearer\s+/i, "");
  const { data: auth } = await db.auth.getUser(jwt);
  const user = auth?.user;
  if (!user) return reply({ error: "sign_in", message: "Sign in to your JARVIS account." }, 401);
  if (!user.email_confirmed_at) return reply({ error: "verify_email", message: "Verify your email first." }, 403);

  let body: Record<string, unknown>;
  try {
    body = await req.json();
  } catch {
    return reply({ error: "bad_request" }, 400);
  }
  if (!body || typeof body !== "object") return reply({ error: "bad_request" }, 400);

  const { data: rows, error: tierError } = await db.rpc("jarvis_tier", { p_user: user.id });
  const plan = Array.isArray(rows) ? rows[0] : rows;
  if (tierError || !plan) return reply({ error: "server", message: "The plan check isn't available right now." }, 500);
  const isAdmin = plan.tier === "admin";

  // Admins may ask for either model, to try them out.
  const which = isAdmin ? (body.model === "free" ? "free" : "pro") : plan.tier === "pro" ? "pro" : "free";
  const model = MODELS[which].ready ? MODELS[which] : MODELS.free;        // Pro never gets less than Free
  const ready = model.ready;

  const { data: profile } = await db.from("profiles").select("share_usage").eq("user_id", user.id).maybeSingle();
  const sharing = isAdmin || !!profile?.share_usage;

  if (body.action === "status") {
    const today = new Date().toISOString().slice(0, 10);
    const { data: used } = await db.from("coder_usage").select("tokens")
      .eq("user_id", user.id).eq("day", today).maybeSingle();
    return reply({
      tier: plan.tier, model: model.name, ready, sharing,
      chat_limit: plan.chat_limit, limit: plan.coder_limit,
      remaining: isAdmin ? plan.coder_limit : Math.max(plan.coder_limit - (used?.tokens ?? 0), 0),
      resets_at: tomorrow(), pro_until: plan.pro_until, boost_until: plan.boost_until,
    });
  }

  if (!sharing) {
    return reply({ error: "share_usage", message: "Turn on usage sharing in Settings › Account to use our models." }, 403);
  }
  const prompt = typeof body.prompt === "string" ? body.prompt.trim() : "";
  if (!prompt) return reply({ error: "bad_request", message: "There's no prompt." }, 400);
  if (prompt.length > MAX_PROMPT) {
    return reply({ error: "too_long", message: `This step is too long for ${model.name}.` }, 413);
  }
  if (!ready) return reply({ error: "not_ready", message: `${model.name} isn't switched on yet.` }, 503);

  const wanted = body.kind === "plan" ? PLAN_TOKENS : model.fileTokens;
  let granted = wanted;
  let day = "";
  if (!isAdmin) {
    const { data, error } = await db.rpc("coder_take",
      { p_user: user.id, p_limit: plan.coder_limit, p_want: wanted });
    const taken = Array.isArray(data) ? data[0] : data;
    if (error || !taken) return reply({ error: "server", message: "The counter isn't available right now." }, 500);
    if (!taken.granted) {
      return reply({
        error: "limit", remaining: taken.remaining, limit: plan.coder_limit, resets_at: tomorrow(),
        message: `You've used today's ${model.name} allowance.`,
      }, 429);
    }
    granted = taken.granted;
    day = taken.day;
  }
  const settle = async (used: number): Promise<number | null> => {
    if (isAdmin) return null;
    const { data } = await db.rpc("coder_settle", { p_user: user.id, p_day: day, p_granted: granted, p_used: used });
    return typeof data === "number" ? data : null;
  };

  try {
    const answer = await model.ask(prompt, granted, deadline);
    if (!answer.finished) {
      await settle(0);
      return reply({ error: "cut_off", message: `This file is too long for ${model.name}.` }, 503);
    }
    const total = await settle(answer.tokens);
    return reply({
      reply: answer.text, model: model.name, tokens: answer.tokens, tier: plan.tier, limit: plan.coder_limit,
      remaining: total === null ? plan.coder_limit : Math.max(plan.coder_limit - total, 0), resets_at: tomorrow(),
    });
  } catch (error) {
    await settle(0);
    console.error("coder:", String(error));
    // The free allowance of the day is used up (ZeroGPU quota or Cloudflare's daily neurons, shared by every user).
    const outOfGpu = /zerogpu quota|exceeded your .*quota|daily free allocation|neurons/i.test(String(error));
    return reply({
      error: outOfGpu ? "out_of_gpu" : "resting",
      message: outOfGpu ? `Today's free GPU time for ${model.name} is used up.` : `${model.name} didn't answer.`,
    }, 503);
  }
});
