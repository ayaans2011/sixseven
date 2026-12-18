import { Component } from "react";
import { BrowserRouter, Routes, Route, Navigate, useSearchParams } from "react-router-dom";
import { Toaster } from "sonner";
import { AuthProvider } from "@/lib/auth";
import ProtectedRoute from "@/components/ProtectedRoute";
import Home from "@/pages/Home";
import About from "@/pages/About";
import ServicesPage from "@/pages/Services";
import Enquiry from "@/pages/Enquiry";
import TrackOrder from "@/pages/TrackOrder";
import Contact from "@/pages/Contact";
import Login from "@/pages/Login";
import Register from "@/pages/Register";
import ForgotPassword from "@/pages/ForgotPassword";
import ResetPassword from "@/pages/ResetPassword";
import ActivateAccount from "@/pages/ActivateAccount";
import AdminLogin from "@/pages/AdminLogin";
import CustomerDashboard from "@/pages/CustomerDashboard";
import AdminDashboard from "@/pages/AdminDashboard";
import AIWorkspace from "@/pages/AIWorkspace";
import "@/App.css";

class AIWorkspaceErrorBoundary extends Component {
  constructor(props) {
    super(props);
    this.state = { hasError: false, errorMessage: "", componentStack: "" };
  }

  static getDerivedStateFromError(error) {
    return {
      hasError: true,
      errorMessage: error instanceof Error ? error.message : String(error || "Unknown rendering error"),
    };
  }

  componentDidCatch(error, info) {
    const componentStack = info?.componentStack || "";
    console.error("ZEROAXIS AI workspace crashed:", error, componentStack);
    this.setState({ componentStack });
  }

  render() {
    if (this.state.hasError) {
      const diagnostic = [
        "ZEROAXIS AI workspace rendering error",
        this.state.errorMessage || "No error message was provided by the browser.",
        this.state.componentStack,
      ].filter(Boolean).join("\n\n");

      return (
        <main className="min-h-screen bg-[#F8F9FA] text-[#0A1128] flex items-center justify-center p-6">
          <section className="max-w-2xl w-full bg-white border border-[#E5E7EB] rounded-sm p-6 shadow-sm">
            <h1 className="text-xl font-semibold mb-2">The AI workspace encountered an error</h1>
            <p className="text-sm text-gray-600 mb-4">Your workspace stopped rendering, but the rest of ZEROAXIS is protected. The diagnostic below helps identify the exact browser-side error. Your saved projects are not deleted by this screen.</p>
            <div className="mb-4 rounded-sm border border-amber-200 bg-amber-50 p-3">
              <p className="text-xs font-semibold uppercase tracking-wide text-amber-900 mb-1">Error details</p>
              <pre className="whitespace-pre-wrap break-words text-xs text-amber-950">{this.state.errorMessage || "The browser did not provide an error message."}</pre>
            </div>
            {this.state.componentStack && (
              <details className="mb-4">
                <summary className="cursor-pointer text-sm font-medium text-gray-700">Component trace</summary>
                <pre className="mt-2 max-h-48 overflow-auto whitespace-pre-wrap break-words rounded bg-gray-50 p-3 text-[11px] text-gray-600">{this.state.componentStack}</pre>
              </details>
            )}
            <div className="flex flex-wrap gap-2">
              <button type="button" onClick={() => navigator.clipboard?.writeText(diagnostic)} className="px-4 py-2 border border-[#00509E] text-[#00509E] rounded-sm">Copy error details</button>
              <button type="button" onClick={() => window.location.reload()} className="px-4 py-2 bg-[#00509E] text-white rounded-sm">Reload workspace</button>
            </div>
          </section>
        </main>
      );
    }
    return this.props.children;
  }
}

function OrdersRedirect() { return <Navigate to="/dashboard/orders" replace />; }

function EntryRoute() {
  const [params] = useSearchParams();
  return params.get("reset_token") ? <Login /> : <Home />;
}

export default function App() {
  return (
    <AuthProvider>
      <BrowserRouter>
        <Toaster richColors position="top-right" />
        <Routes>
          <Route path="/" element={<EntryRoute />} />
          <Route path="/about" element={<About />} />
          <Route path="/services" element={<ServicesPage />} />
          <Route path="/enquiry" element={<Enquiry />} />
          <Route path="/track" element={<TrackOrder />} />
          <Route path="/contact" element={<Contact />} />
          <Route path="/ai" element={<ProtectedRoute><AIWorkspaceErrorBoundary><AIWorkspace /></AIWorkspaceErrorBoundary></ProtectedRoute>} />
          <Route path="/login" element={<Login />} />
          <Route path="/register" element={<Register />} />
          <Route path="/forgot-password" element={<ForgotPassword />} />
          <Route path="/reset-password" element={<ResetPassword />} />
          <Route path="/activate-account" element={<ActivateAccount />} />
          <Route path="/admin-login" element={<AdminLogin />} />
          <Route path="/admin-login.html" element={<AdminLogin />} />
          <Route path="/orders" element={<ProtectedRoute><OrdersRedirect /></ProtectedRoute>} />
          <Route path="/dashboard/*" element={<ProtectedRoute><CustomerDashboard /></ProtectedRoute>} />
          <Route path="/admin/*" element={<ProtectedRoute role="admin"><AdminDashboard /></ProtectedRoute>} />
          <Route path="*" element={<Navigate to="/" replace />} />
        </Routes>
      </BrowserRouter>
    </AuthProvider>
  );
}
