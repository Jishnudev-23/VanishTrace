// Shows a small, fixed part of Markdown (bold, bullet and numbered lines) in model replies.
// Everything becomes React text nodes: never HTML, links or images, because a reply can
// repeat text from scanned pages.
const inline = (text) =>
  text
    .split(/(\*\*[^*]+\*\*)/g)
    .map((part, i) =>
      part.length > 4 && part.startsWith("**") && part.endsWith("**") ? (
        <strong key={i}>{part.slice(2, -2)}</strong>
      ) : (
        part
      ),
    );

export default function RichText({ text }) {
  return (
    <div className="text">
      {String(text)
        .split("\n")
        .map((line, i) => {
          const m = line.match(/^\s*([-*•]|\d+[.)])\s+(.*)$/);
          if (m)
            return (
              <div key={i} className="li">
                <span className="mark">{/\d/.test(m[1]) ? m[1] : "•"}</span>
                <span>{inline(m[2])}</span>
              </div>
            );
          return line.trim() ? <p key={i}>{inline(line.replace(/^#+\s+/, ""))}</p> : null;
        })}
    </div>
  );
}
