import { cn } from "@/lib/utils";

/** A "did you mean" suggestion returned by instant search. */
export interface SearchSuggestion {
    kind: "identifier" | "spelling";
    not_found: string;
    suggestion: string;
    name?: string | null;
    entity_type?: string | null;
    web_url?: string | null;
}

interface DidYouMeanProps {
    suggestions: SearchSuggestion[];
    onPick: (query: string) => void;
    className?: string;
}

/**
 * Shows "did you mean" suggestions for an ID or word that matched nothing.
 * Clicking a suggestion runs that search.
 */
export const DidYouMean: React.FC<DidYouMeanProps> = ({ suggestions, onPick, className }) => {
    if (suggestions.length === 0) return null;

    return (
        <div className={cn("mt-3 space-y-1 text-sm", className)}>
            {suggestions.map((s) => (
                <div key={`${s.not_found}-${s.suggestion}`} className="text-muted-foreground">
                    {s.kind === "identifier"
                        ? <><span className="font-medium text-foreground">{s.not_found}</span> was not found. </>
                        : <>No match for <span className="font-medium text-foreground">{s.not_found}</span>. </>}
                    Did you mean{" "}
                    <button
                        type="button"
                        onClick={() => onPick(s.suggestion)}
                        className="font-medium text-primary underline-offset-2 hover:underline"
                    >
                        {s.kind === "identifier" && s.name ? s.name : s.suggestion}
                    </button>
                    {s.kind === "identifier" && s.name && (
                        <span className="ml-1 text-xs">({s.suggestion})</span>
                    )}
                    ?
                </div>
            ))}
        </div>
    );
};
