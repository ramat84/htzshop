import { useEffect, useRef, useState } from 'react';
import type { MouseEvent } from 'react';
import { flushSync } from 'react-dom';
import type { InitialPageData } from '../types/product';
import ResultsGrid from './ResultsGrid';
import SearchBox from './SearchBox';
import { buildSearchUrl } from './src/query';

export interface AppProps {
    initialData: InitialPageData;
}

const searchLoadingMessages = [
    'יצאנו לסיבוב בין המדפים 🛒',
    'בודקים גם במדף הגבוה. הבאנו שרפרף 🪜',
    'העגלה עם הגלגל העקום דווקא די זריזה 🛒',
    'גם החתול של המחסן הצטרף לחיפושים 🐈',
    'מצאנו גרב בודדה. ממשיכים לחפש 🧦',
];

function SearchLoadingMessage() {
    const [messageIndex, setMessageIndex] = useState(0);

    useEffect(() => {
        const timer = window.setInterval(() => {
            // Commit the new line even while the browser waits for the next page.
            flushSync(() => {
                setMessageIndex((index) => (index + 1) % searchLoadingMessages.length);
            });
        }, 3000);

        return () => window.clearInterval(timer);
    }, []);

    return <p aria-hidden="true">{searchLoadingMessages[messageIndex]}</p>;
}

export default function App({ initialData }: AppProps) {
    const [inputQuery, setInputQuery] = useState(initialData.query);
    const [pendingAction, setPendingAction] = useState<'search' | 'retry' | null>(null);
    const searchInputRef = useRef<HTMLInputElement | null>(null);

    const homeUrl = initialData.base_path === '' ? '/' : `${initialData.base_path}/`;

    useEffect(() => {
        const handlePageShow = (event: PageTransitionEvent): void => {
            if (!event.persisted) {
                return;
            }

            setPendingAction(null);
            setInputQuery(initialData.query);
        };

        window.addEventListener('pageshow', handlePageShow);
        if (window.location.hash === '#search-input') {
            searchInputRef.current?.focus();
        }

        return () => {
            window.removeEventListener('pageshow', handlePageShow);
        };
    }, [initialData.query]);

    const handleSearchAnchorClick = (event: MouseEvent<HTMLAnchorElement>): void => {
        if (searchInputRef.current) {
            event.preventDefault();
            searchInputRef.current.focus();
            searchInputRef.current.scrollIntoView({ block: 'center' });
        }
    };

    const handleSearchSubmit = (): void => {
        const nextUrl = buildSearchUrl(initialData.base_path, inputQuery);
        flushSync(() => {
            setPendingAction('search');
        });
        window.location.assign(nextUrl);
    };

    const handleRetry = (): void => {
        flushSync(() => {
            setPendingAction('retry');
        });
        window.location.reload();
    };

    const showHeroAndSearch = initialData.page !== 'not_found';

    return (
        <div className="min-h-screen flex flex-col bg-[#f7f7f8] text-neutral-950">
            <header className="bg-white border-b border-neutral-200/80">
                <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 h-16 flex items-center justify-between gap-4">
                    <a
                        href={homeUrl}
                        aria-label="htzone דף הבית"
                        className="min-h-[44px] inline-flex items-center px-1 text-neutral-950 hover:opacity-80 transition-opacity"
                    >
                        <span dir="ltr" className="inline-flex items-baseline gap-1">
                            <span className="text-2xl font-extrabold tracking-tight">htzone</span>
                            <span
                                className="inline-block w-2.5 h-2.5 rounded-full bg-[#a3e635]"
                                aria-hidden="true"
                            />
                        </span>
                    </a>
                    <a
                        href={`${homeUrl}#search-input`}
                        onClick={handleSearchAnchorClick}
                        className="min-h-[44px] inline-flex items-center gap-2 px-2 text-sm sm:text-base font-medium text-neutral-600 hover:text-neutral-950 transition-colors"
                    >
                        <span>חיפוש מוצרים</span>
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
                    </a>
                </div>
            </header>

            <main className="flex-1 w-full max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 py-10 sm:py-14 min-w-0">
                {showHeroAndSearch ? (
                    <>
                        <section className="text-center max-w-3xl mx-auto">
                            <h1 className="text-3xl sm:text-4xl lg:text-[2.65rem] font-extrabold tracking-tight text-neutral-950">
                                מה בא לכם למצוא?
                            </h1>
                            <p className="mt-2.5 text-base sm:text-lg text-neutral-500">
                                תארו מה אתם מחפשים, אנחנו נמצא מוצרים מתאימים
                            </p>
                            <SearchBox
                                query={inputQuery}
                                inputRef={searchInputRef}
                                isSubmitting={pendingAction !== null}
                                onQueryChange={setInputQuery}
                                onSubmit={handleSearchSubmit}
                            />
                        </section>

                        {pendingAction !== null ? (
                            <div className="mt-10 flex flex-col items-center justify-center gap-3 text-center text-base font-medium text-neutral-600">
                                <div className="htzshop-spinner" aria-hidden="true" />
                                <p role="status" className={pendingAction === 'search' ? 'sr-only' : undefined}>
                                    {pendingAction === 'retry' ? 'מנסים שוב...' : 'מחפשים מוצרים...'}
                                </p>
                                {pendingAction === 'search' && <SearchLoadingMessage />}
                            </div>
                        ) : initialData.page === 'error' ? (
                            <div
                                role="alert"
                                className="mt-10 max-w-xl mx-auto rounded-2xl bg-white border border-red-200 p-6 text-center shadow-xs"
                            >
                                <p className="text-base font-medium text-neutral-900">
                                    {initialData.error ?? 'לא ניתן לטעון את קטלוג המוצרים כרגע. נסו שוב בעוד מספר רגעים.'}
                                </p>
                                <button
                                    type="button"
                                    onClick={handleRetry}
                                    className="mt-4 inline-flex items-center justify-center rounded-full bg-neutral-950 hover:bg-neutral-800 text-white px-6 min-h-[44px] text-sm font-medium transition-colors cursor-pointer"
                                >
                                    נסו שוב
                                </button>
                            </div>
                        ) : initialData.page === 'search' && initialData.products.length === 0 ? (
                            <div className="mt-12 text-center">
                                <p
                                    dir="auto"
                                    className="bidi-plaintext text-lg font-medium text-neutral-800"
                                >
                                    לא נמצאו מוצרים עבור &quot;{initialData.query}&quot;
                                </p>
                                {initialData.message ? (
                                    <p
                                        data-testid="search-message"
                                        className="mt-2 text-base text-neutral-600"
                                    >
                                        {initialData.message}
                                    </p>
                                ) : (
                                    <p className="mt-2 text-sm text-neutral-500">
                                        נסו לחפש מילות מפתח אחרות
                                    </p>
                                )}
                            </div>
                        ) : initialData.page === 'search' && initialData.products.length > 0 ? (
                            <ResultsGrid
                                products={initialData.products}
                                basePath={initialData.base_path}
                                message={initialData.message}
                            />
                        ) : null}
                    </>
                ) : (
                    <section className="max-w-xl mx-auto text-center py-12">
                        <h1 className="text-3xl sm:text-4xl font-extrabold text-neutral-950">
                            העמוד שחיפשתם לא נמצא
                        </h1>
                        <p className="mt-3 text-base text-neutral-500">
                            הכתובת שביקשתם אינה קיימת באתר.
                        </p>
                        <a
                            href={homeUrl}
                            className="mt-6 inline-flex items-center justify-center rounded-full bg-neutral-950 hover:bg-neutral-800 text-white px-6 min-h-[44px] text-sm sm:text-base font-medium transition-colors"
                        >
                            חזרה לדף הבית
                        </a>
                    </section>
                )}
            </main>
        </div>
    );
}
