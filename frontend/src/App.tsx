import { BrowserRouter, Route, Routes } from "react-router-dom";
import "./styles.css";
import { AppProvider } from "./AppContext";
import { AppShell } from "./layout/AppShell";
import { Home } from "./pages/Home";
import { PricingCycles } from "./pages/PricingCycles";
import { PricingCycleDetail } from "./pages/PricingCycleDetail";
import { Recommendations } from "./pages/Recommendations";
import { RecommendationDetail } from "./pages/RecommendationDetail";
import { Products } from "./pages/Products";
import { ProductDetail } from "./pages/ProductDetail";
import { Stores } from "./pages/Stores";
import { StoreDetail } from "./pages/StoreDetail";
import { Analytics } from "./pages/Analytics";
import { Replay } from "./pages/Replay";
import { AuditLog } from "./pages/AuditLog";
import { Settings } from "./pages/Settings";

export default function App() {
  return (
    <AppProvider>
      <BrowserRouter>
        <Routes>
          <Route element={<AppShell />}>
            <Route path="/" element={<Home />} />
            <Route path="/pricing-cycles" element={<PricingCycles />} />
            <Route path="/pricing-cycles/:date" element={<PricingCycleDetail />} />
            <Route path="/recommendations" element={<Recommendations />} />
            <Route path="/recommendations/:id" element={<RecommendationDetail />} />
            <Route path="/products" element={<Products />} />
            <Route path="/products/:skuId" element={<ProductDetail />} />
            <Route path="/stores" element={<Stores />} />
            <Route path="/stores/:locationId" element={<StoreDetail />} />
            <Route path="/analytics" element={<Analytics />} />
            <Route path="/replay" element={<Replay />} />
            <Route path="/audit-log" element={<AuditLog />} />
            <Route path="/settings" element={<Settings />} />
          </Route>
        </Routes>
      </BrowserRouter>
    </AppProvider>
  );
}
