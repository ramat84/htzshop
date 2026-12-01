export type PageKind = 'home' | 'search' | 'error' | 'not_found';

export interface Product {
    id: string;
    name: string;
    image_url: string;
    price: number;
}

export interface InitialPageData {
    page: PageKind;
    query: string;
    products: Product[];
    error: string | null;
    base_path: string;
}
