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
    this.state = { hasError: false };
  }

  static getDerivedStateFromError() {
    return { hasError: true };
  }

  componentDidCatch(error, info) {
    console.error("ZEROAXIS AI workspace crashed:", error, info?.componentStack);
  }

  render() {
    if (this.state.hasError) {
      return (
        <main className="min-h-screen bg-[#F8F9FA] text-[#0A1128] flex items-center justify-center p-6">
          <section className="max-w-lg bg-white border border-[#E5E7EB] rounded-sm p-6 shadow-sm">
            <h1 className="text-xl font-semibold mb-2">The AI workspace encountered an error</h1>
            <p className="text-sm text-gray-600 mb-5">Your workspace stopped rendering, but the rest of ZEROAXIS is protected. Reload this page to try again. If generation failed, check your project list before submitting another prompt.</p>
            <button type="button" onClick={() => window.location.reload()} className="px-4 py-2 bg-[#00509E] text-white rounded-sm">Reload workspace</button>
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
