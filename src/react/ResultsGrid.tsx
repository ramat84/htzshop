import type { Product } from '../types/product';
import ProductCard from './ProductCard';

export interface ResultsGridProps {
    products: Product[];
    basePath?: string;
    message?: string | null;
}

export default function ResultsGrid({ products, basePath = '', message = null }: ResultsGridProps) {
    return (
        <section aria-labelledby="results-heading" className="mt-10 sm:mt-12 min-w-0">
            <h2
                id="results-heading"
                className="text-xl sm:text-2xl font-bold text-neutral-950 mb-5 sm:mb-6"
            >
                מצאנו מוצרים בשבילכם
            </h2>
            {message ? (
                <p
                    data-testid="search-message"
                    className="-mt-2 sm:-mt-3 mb-5 sm:mb-6 text-base text-neutral-600"
                >
                    {message}
                </p>
            ) : null}
            <div className="grid grid-cols-1 sm:grid-cols-2 md:grid-cols-3 lg:grid-cols-4 gap-5 sm:gap-6">
                {products.map((product) => (
                    <ProductCard key={product.id} product={product} basePath={basePath} />
                ))}
            </div>
        </section>
    );
}
