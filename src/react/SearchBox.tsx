import type { FormEvent, RefObject } from 'react';

export interface SearchBoxProps {
    query: string;
    inputRef: RefObject<HTMLInputElement | null>;
    isSubmitting: boolean;
    onQueryChange: (nextQuery: string) => void;
    onSubmit: () => void;
}

export default function SearchBox({
    query,
    inputRef,
    isSubmitting,
    onQueryChange,
    onSubmit,
}: SearchBoxProps) {
    const handleSubmit = (event: FormEvent<HTMLFormElement>): void => {
        event.preventDefault();
        onSubmit();
    };

    const handleClear = (): void => {
        onQueryChange('');
        inputRef.current?.focus();
    };

    return (
        <form
            onSubmit={handleSubmit}
            role="search"
            className="mt-7 sm:mt-8 max-w-2xl mx-auto w-full"
        >
            <div className="flex items-center gap-1.5 sm:gap-2 bg-white rounded-full border border-neutral-200 shadow-sm focus-within:border-neutral-400 focus-within:shadow transition-all p-1.5 sm:p-2 w-full min-w-0">
                {query.length > 0 ? (
                    <button
                        type="button"
                        onClick={handleClear}
                        aria-label="נקה חיפוש"
                        className="min-w-[44px] min-h-[44px] shrink-0 inline-flex items-center justify-center rounded-full text-neutral-400 hover:text-neutral-700 hover:bg-neutral-100 transition-colors cursor-pointer"
                    >
                        <svg
                            className="w-4 h-4"
                            viewBox="0 0 24 24"
                            fill="none"
                            stroke="currentColor"
                            strokeWidth="2"
                            strokeLinecap="round"
                            aria-hidden="true"
                        >
                            <path d="M18 6L6 18M6 6l12 12" />
                        </svg>
                    </button>
                ) : null}
                <input
                    ref={inputRef}
                    id="search-input"
                    type="text"
                    dir="auto"
                    value={query}
                    onChange={(event) => onQueryChange(event.target.value)}
                    placeholder="מה תרצו לחפש?"
                    aria-label="חיפוש מוצרים"
                    className="bidi-plaintext flex-1 min-w-0 bg-transparent px-3 sm:px-4 py-2 min-h-[44px] text-base text-neutral-900 placeholder:text-neutral-400 focus:outline-none"
                />
                <button
                    type="submit"
                    disabled={isSubmitting}
                    className="min-h-[44px] px-5 sm:px-6 shrink-0 inline-flex items-center justify-center gap-2 rounded-full bg-neutral-950 hover:bg-neutral-800 active:bg-neutral-900 text-white text-sm sm:text-base font-medium transition-colors cursor-pointer disabled:opacity-70"
                >
                    <span>חיפוש</span>
                    <svg
                        className="w-4 h-4"
                        viewBox="0 0 24 24"
                        fill="none"
                        stroke="currentColor"
                        strokeWidth="2"
                        strokeLinecap="round"
                        strokeLinejoin="round"
                        aria-hidden="true"
                    >
                        <circle cx="11" cy="11" r="7" />
                        <path d="M21 21l-4.35-4.35" />
                    </svg>
                </button>
            </div>
        </form>
    );
}
