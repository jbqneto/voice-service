import {defineConfig} from 'vite';
import react from '@vitejs/plugin-react';
export default defineConfig({plugins:[react()],optimizeDeps:{exclude:['pocket-tts-js']},worker:{format:'es'},server:{proxy:Object.fromEntries(['/api','/v1','/health'].map(p=>[p,{target:'http://127.0.0.1:8080',changeOrigin:false}]))}});
