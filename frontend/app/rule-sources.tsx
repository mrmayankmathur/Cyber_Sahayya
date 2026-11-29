import type { RuleAnswer } from "../lib/api";

type Props = { answer: RuleAnswer; t: (en: string, hi: string, ta: string) => string };

export function RuleSources({ answer, t }: Props) {
  if (!answer.citations.length) return null;
  return <details className="rule-sources">
    <summary>{t("Official sources", "सरकारी स्रोत", "அரசு ஆதாரங்கள்")} ({answer.citations.length})</summary>
    <ul>{answer.citations.map(citation => <li key={citation.id}>
      <a href={citation.source_url} target="_blank" rel="noreferrer" lang="en">{citation.source_title}</a>
      <div lang="en">{citation.section}</div>
      <blockquote lang="en" translate="no">{citation.excerpt}</blockquote>
      <small>{t("Checked", "जाँच की तारीख", "சரிபார்த்த நாள்")} <time dateTime={citation.checked_on}>{citation.checked_on}</time>
        {citation.effective_date && <> · {t("Effective from", "लागू होने की तारीख", "அமலுக்கு வந்த நாள்")} <time dateTime={citation.effective_date}>{citation.effective_date}</time></>}
      </small>
    </li>)}</ul>
  </details>;
}
