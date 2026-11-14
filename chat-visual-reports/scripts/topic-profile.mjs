import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const skillDir = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const profileDir = path.join(skillDir, "profiles");
const regexCache = new Map();
const directOutputFieldsByRuleSet = {
  topicRules: ["title", "summary"],
  essenceRules: ["method", "tool", "summary", "text"],
  coverHooks: ["text"],
  quoteRules: ["quote", "summary"],
  corePointRules: ["summary"],
  personSummaryRules: ["summary"]
};

function readJson(file) {
  return JSON.parse(fs.readFileSync(file, "utf8").replace(/^\uFEFF/, ""));
}

function unique(items) {
  const seen = new Set();
  const out = [];
  for (const item of items || []) {
    const text = String(item ?? "").trim();
    if (!text || seen.has(text)) continue;
    seen.add(text);
    out.push(text);
  }
  return out;
}

function profilePath(value) {
  const name = String(value || "default").trim() || "default";
  if (fs.existsSync(name)) return path.resolve(name);
  if (path.extname(name)) {
    const candidate = path.join(profileDir, name);
    if (fs.existsSync(candidate)) return candidate;
  }
  return path.join(profileDir, `${name}.json`);
}

function mergeProfile(base, next) {
  const merged = { ...base, ...next };
  merged.allowDirectOutput = Boolean(next.allowDirectOutput === true);
  for (const key of ["keywords", "knowledgeTerms", "insightTerms", "quoteBoostTerms"]) {
    merged[key] = unique([...(next[key] || []), ...(base[key] || [])]);
  }
  for (const key of [
    "memberTypeRules",
    "personaTypeRules",
    "topicRules",
    "essenceRules",
    "coverHooks",
    "quoteRules",
    "corePointRules",
    "personSummaryRules"
  ]) {
    merged[key] = [...(next[key] || []), ...(base[key] || [])];
  }
  return merged;
}

export function compilePattern(pattern) {
  const source = String(pattern || "").trim();
  if (!source) return /$a/;
  if (!regexCache.has(source)) {
    regexCache.set(source, new RegExp(source, "i"));
  }
  return regexCache.get(source);
}

export function termsPattern(terms) {
  const source = unique(terms)
    .map((term) => term.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"))
    .join("|");
  return source ? new RegExp(source, "i") : /$a/;
}

export function matchProfileRule(rules, text) {
  const value = String(text ?? "");
  for (const rule of rules || []) {
    if (compilePattern(rule.pattern).test(value)) return rule;
  }
  return null;
}

export function scoreProfileRules(rules, text) {
  const value = String(text ?? "");
  return (rules || [])
    .map((rule) => {
      const pattern = compilePattern(rule.pattern);
      const matches = value.match(new RegExp(pattern.source, "gi"));
      return { rule, score: matches ? matches.length : 0 };
    })
    .sort((a, b) => b.score - a.score);
}

export function loadTopicProfile(value = "default") {
  const requested = String(value || "default").trim() || "default";
  const defaultFile = profilePath("default");
  const base = fs.existsSync(defaultFile) ? readJson(defaultFile) : { name: "default" };
  const file = profilePath(requested);
  if (!fs.existsSync(file)) {
    return finalizeProfile(base);
  }
  const raw = readJson(file);
  const profile = requested === "default" || raw.extends === ""
    ? raw
    : mergeProfile(base, raw);
  return finalizeProfile(profile);
}

function sanitizeDirectOutputRules(profile) {
  if (profile.allowDirectOutput === true) {
    return { profile, sanitizedOutputFields: [] };
  }
  const sanitizedOutputFields = [];
  const next = { ...profile, allowDirectOutput: false };
  for (const [ruleSet, fields] of Object.entries(directOutputFieldsByRuleSet)) {
    next[ruleSet] = (profile[ruleSet] || []).map((rule) => {
      const safeRule = { ...rule };
      for (const field of fields) {
        if (Object.prototype.hasOwnProperty.call(safeRule, field)) {
          delete safeRule[field];
          sanitizedOutputFields.push(`${ruleSet}.${field}`);
        }
      }
      return safeRule;
    });
  }
  return {
    profile: next,
    sanitizedOutputFields: unique(sanitizedOutputFields)
  };
}

function finalizeProfile(profile) {
  const sanitized = sanitizeDirectOutputRules(profile);
  profile = sanitized.profile;
  const out = {
    ...profile,
    name: profile.name || "default",
    keywords: unique(profile.keywords || []),
    knowledgeTerms: unique(profile.knowledgeTerms || []),
    insightTerms: unique(profile.insightTerms || profile.knowledgeTerms || []),
    quoteBoostTerms: unique(profile.quoteBoostTerms || profile.insightTerms || [])
  };
  out.knowledgePattern = termsPattern(out.knowledgeTerms);
  out.insightPattern = termsPattern(out.insightTerms);
  out.quoteBoostPattern = termsPattern(out.quoteBoostTerms);
  out.imagePositioning = out.imagePositioning || "群聊高频讨论观察";
  out.visualMotif = out.visualMotif || "主题节点与分叉脉络";
  out.outputPolicy = {
    allowDirectOutput: profile.allowDirectOutput === true,
    sanitizedOutputFields: sanitized.sanitizedOutputFields,
    rule: profile.allowDirectOutput === true
      ? "profile 可直接输出文案；仅用于人工确认的专属 profile。"
      : "profile 仅作为识别规则库；标题、金句、总结必须来自当前消息 evidence。"
  };
  return out;
}
