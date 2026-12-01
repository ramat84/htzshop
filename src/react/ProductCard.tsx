import { useState } from 'react';
import type { Product } from '../types/product';
import { isSafeHttpUrl } from './src/query';

export interface ProductCardProps {
    product: Product;
    basePath?: string;
}

function formatPrice(price: number): string {
    const formatted = Number.isInteger(price)
        ? String(price)
        : price.toFixed(2).replace(/\.00$/, '');
    return `₪${formatted}`;
}

export default function ProductCard({ product, basePath = '' }: ProductCardProps) {
    const [imageFailed, setImageFailed] = useState(false);
    const imageUrl = product.image_url.trim();
    const isLocalUpload = /^\/uploads\/[a-z0-9_-]+\.webp$/i.test(imageUrl);
    const hasSafeImage = !imageFailed && (isLocalUpload || isSafeHttpUrl(imageUrl));
    const hasPrice = typeof product.price === 'number' && Number.isFinite(product.price);

    return (
        <article className="min-w-0 flex flex-col rounded-2xl bg-white border border-neutral-200/80 overflow-hidden shadow-xs hover:shadow-md transition-shadow">
            <div className="w-full aspect-square bg-neutral-100 overflow-hidden">
                {hasSafeImage ? (
                    <img
                        src={isLocalUpload ? basePath + imageUrl : imageUrl}
                        alt={product.name}
                        loading="lazy"
                        className="w-full h-full object-cover object-center block"
                        onError={() => setImageFailed(true)}
                    />
                ) : (
                    <div
                        role="img"
                        aria-label={product.name}
                        className="w-full h-full bg-neutral-100 flex items-center justify-center text-neutral-300"
                    >
                        <svg
                            className="w-12 h-12"
                            viewBox="0 0 24 24"
                            fill="none"
                            stroke="currentColor"
                            strokeWidth="1.5"
                            aria-hidden="true"
                        >
                            <rect x="3" y="3" width="18" height="18" rx="2" />
                            <circle cx="8.5" cy="8.5" r="1.5" />
                            <path d="M21 15l-5-5L5 21" />
                        </svg>
                    </div>
                )}
            </div>
            <div className="p-4 flex flex-col items-center text-center gap-1.5 flex-1 min-w-0">
                <h3
                    dir="auto"
                    className="bidi-plaintext w-full min-w-0 text-base font-medium text-neutral-800 leading-snug line-clamp-2"
                >
                    {product.name}
                </h3>
                {hasPrice && product.price !== undefined ? (
                    <p
                        dir="ltr"
                        className="text-xl font-bold text-neutral-950 tabular-nums"
                    >
                        {formatPrice(product.price)}
                    </p>
                ) : null}
            </div>
        </article>
    );
}
