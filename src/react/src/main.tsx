import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';
import type { InitialPageData } from '../../types/product';
import App from '../App';
import './index.css';

function readInitialData(): InitialPageData {
    const fallback: InitialPageData = {
        page: 'error',
        query: '',
        products: [],
        error: 'לא ניתן לטעון את נתוני העמוד.',
        base_path: '',
    };

    const dataElement = document.getElementById('initial-data');
    if (!dataElement || !dataElement.textContent) {
        return fallback;
    }

    try {
        return JSON.parse(dataElement.textContent) as InitialPageData;
    } catch {
        return fallback;
    }
}

const rootElement = document.getElementById('root');
if (rootElement) {
    createRoot(rootElement).render(
        <StrictMode>
            <App initialData={readInitialData()} />
        </StrictMode>
    );
}
