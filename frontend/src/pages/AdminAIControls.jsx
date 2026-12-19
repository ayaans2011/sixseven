import { useCallback, useEffect, useState } from "react";
import api, { formatApiErrorDetail } from "@/lib/api";
import { toast } from "sonner";

const money = (v) => v == null ? "—" : "₹" + Number(v).toLocaleString("en-IN", { maximumFractionDigits: 2 });
const card = "zx-card";
export default function AdminAIControls() {
  const [tab,setTab] = useState("customers");
  const [q,setQ] = useState("");
  const [customers,setCustomers] = useState([]);
  const [selected,setSelected] = useState(null);
  const [record,setRecord] = useState(null);
  const [payments,setPayments] = useState([]);
  const [offer,setOffer] = useState({threshold_inr:500,bonus_percent:10,enabled:true,minimum_topup_inr:10,maximum_topup_inr:50000});
  const [catalog,setCatalog] = useState([]);
  const [events,setEvents] = useState({alerts:[],spans:[]});
  const [overview,setOverview] = useState(null);
  const [adjust,setAdjust] = useState({action:"add",credits:"10",reason:"Customer support adjustment",reference:""});
  const [busy,setBusy] = useState(false);
  const loadCustomers = useCallback(async () => { const r=await api.get("/ai/admin/customers",{params:{q}}); setCustomers(r.data); },[q]);
  const load = useCallback(async () => {
    setBusy(true);
    try {
      if(tab==="customers") await loadCustomers();
      if(tab==="payments") { const r=await api.get("/ai/admin/payments"); setPayments(r.data); }
      if(tab==="offers") { const r=await api.get("/ai/admin/offers"); setOffer(r.data); }
      if(tab==="catalog") { const r=await api.get("/ai/admin/model-catalog"); setCatalog(r.data.models||[]); }
      if(tab==="events") { const r=await api.get("/ai/admin/observability"); setEvents(r.data); }
      if(tab==="overview") { const r=await api.get("/ai/admin/company-overview"); setOverview(r.data); }
    } catch(e) { toast.error(formatApiErrorDetail(e.response?.data?.detail)||"Could not load admin AI controls."); }
    finally { setBusy(false); }
  },[tab,loadCustomers]);
  useEffect(()=>{ load(); },[load]);
  const openCustomer = async (c) => {
    setSelected(c); setRecord(null);
    try { const r=await api.get("/ai/admin/customers/"+c.id); setRecord(r.data); }
    catch(e){ toast.error(formatApiErrorDetail(e.response?.data?.detail)); }
  };
  const adjustWallet = async (e) => {
    e.preventDefault();
    if(!selected) return;
    setBusy(true);
    try {
      const r=await api.post("/ai/admin/wallet/adjust",{customer_id:selected.id,...adjust});
      toast.success("Wallet adjustment saved. New balance: "+r.data.balance+" credits.");
      const fresh=await api.get("/ai/admin/customers/"+selected.id); setRecord(fresh.data); await loadCustomers();
    } catch(e){ toast.error(formatApiErrorDetail(e.response?.data?.detail)); }
    finally { setBusy(false); }
  };
  const saveOffer = async (e) => {
    e.preventDefault(); setBusy(true);
    try { const r=await api.put("/ai/admin/offers",offer); setOffer(r.data); toast.success("Recharge offer settings saved."); }
    catch(e){ toast.error(formatApiErrorDetail(e.response?.data?.detail)); }
    finally { setBusy(false); }
  };
  const tabs=[["overview","Company overview"],["customers","Customers & wallets"],["payments","Payments"],["offers","Recharge offers"],["catalog","Official model prices"],["events","Provider monitoring"]];
  return <div className="space-y-4">
    <div className="flex flex-wrap justify-between items-center gap-3"><div><h2 className="font-serif text-2xl font-bold text-[#0A1128]">AI finance & controls</h2><p className="text-sm text-[#64748B]">Customer wallets, verified payments, offers and AICredits cost monitoring.</p></div><button className="zx-btn-outline" onClick={load} disabled={busy}>{busy?"Loading…":"Refresh"}</button></div>
    <div className="flex flex-wrap gap-2">{tabs.map(([id,label])=><button key={id} onClick={()=>setTab(id)} className={tab===id?"zx-btn-primary":"zx-btn-outline"}>{label}</button>)}</div>
    {tab==="overview"&&overview&&<div className="space-y-4">
      <p className="text-xs text-slate-500">All-time collection totals with a separate last-30-days view. Refresh to recalculate.</p>
      <section className="grid sm:grid-cols-2 xl:grid-cols-4 gap-3">
        {[
          ["Registered customers",overview.customer_metrics.registered_customers],
          ["Paying AI customers",overview.customer_metrics.paying_customers_all_time],
          ["Verified cash received",money(overview.payments.verified_cash_received_all_time_inr)],
          ["AI operations",Number(overview.usage.ai_operations_all_time||0).toLocaleString("en-IN")],
          ["AI provider cost",money(overview.usage.provider_cost_all_time_inr)],
          ["Preview cost estimate",money(overview.previews.estimated_cost_all_time_inr)],
          ["Outstanding credits",Number(overview.wallets.outstanding_customer_credits||0).toLocaleString("en-IN")],
          ["Credit face-value estimate",money(overview.wallets.outstanding_credit_face_value_estimate_inr)]
        ].map(([label,value])=><div className={card} key={label}><p className="text-xs text-slate-500">{label}</p><p className="text-2xl font-semibold mt-1">{value}</p></div>)}
      </section>
      <section className={card}>
        <h3 className="font-semibold text-lg">Business contribution estimate</h3>
        <div className="grid sm:grid-cols-2 xl:grid-cols-4 gap-3 mt-3">
          <div><p className="text-xs text-slate-500">Last 30 days verified receipts</p><b>{money(overview.payments.verified_cash_received_last_30_days_inr)}</b></div>
          <div><p className="text-xs text-slate-500">Last 30 days provider cost</p><b>{money(overview.usage.provider_cost_last_30_days_inr)}</b></div>
          <div><p className="text-xs text-slate-500">Recorded AI + preview costs</p><b>{money(overview.profitability.estimated_costs_inr)}</b></div>
          <div><p className="text-xs text-slate-500">Cash contribution before fixed overhead</p><b>{money(overview.profitability.cash_contribution_estimate_before_fixed_overhead_inr)}</b></div>
        </div>
        <p className="text-xs text-amber-700 mt-3">{overview.profitability.explanation} Status: {overview.profitability.status}. Missing-cost usage records: {overview.usage.provider_usage_records_missing_cost}; previews without a configured rate: {overview.previews.runs_missing_configured_rate}.</p>
      </section>
      <section className={card}>
        <h3 className="font-semibold">Usage totals</h3>
        <div className="grid sm:grid-cols-3 gap-3 mt-2 text-sm">
          <div>Input tokens: <b>{Number(overview.usage.input_tokens_all_time||0).toLocaleString("en-IN")}</b></div>
          <div>Output tokens: <b>{Number(overview.usage.output_tokens_all_time||0).toLocaleString("en-IN")}</b></div>
          <div>Total tokens: <b>{Number(overview.usage.total_tokens_all_time||0).toLocaleString("en-IN")}</b></div>
        </div>
        <p className="text-xs text-slate-500 mt-2">{overview.customer_metrics.customer_count_note}</p>
      </section>
    </div>}
    {tab==="customers" && <>
      <div className={card}><div className="flex flex-wrap gap-2"><input className="zx-input flex-1 min-w-[200px]" placeholder="Search customer name, email or ID" value={q} onChange={e=>setQ(e.target.value)}/><button className="zx-btn-primary" onClick={loadCustomers}>Search</button></div></div>
      <div className="overflow-x-auto"><table className="zx-table"><thead><tr><th>Customer</th><th>Email</th><th>Wallet credits</th><th>Verified paid</th><th>Payments</th><th></th></tr></thead><tbody>{customers.map(c=><tr key={c.id}><td>{c.name||"—"}</td><td>{c.email}</td><td>{Number(c.wallet_balance).toLocaleString("en-IN")}</td><td>{money(c.paid_inr)}</td><td>{c.payment_count}</td><td><button className="zx-link" onClick={()=>openCustomer(c)}>Manage</button></td></tr>)}{!customers.length&&<tr><td colSpan="6">No customers found.</td></tr>}</tbody></table></div>
      {selected&&<section className={card+" space-y-3"}><div className="flex justify-between gap-2"><div><h3 className="font-semibold text-lg">{selected.name} · {selected.email}</h3><p className="text-sm text-slate-500">Wallet: {record?.wallet_balance??"Loading…"} credits</p></div><button className="zx-btn-outline" onClick={()=>{setSelected(null);setRecord(null);}}>Close</button></div>
        <form onSubmit={adjustWallet} className="grid md:grid-cols-4 gap-2 items-end"><div><label className="zx-label">Action</label><select className="zx-input" value={adjust.action} onChange={e=>setAdjust({...adjust,action:e.target.value})}><option value="add">Add credits</option><option value="deduct">Deduct credits</option></select></div><div><label className="zx-label">Credits</label><input required type="number" min="0.001" step="0.001" className="zx-input" value={adjust.credits} onChange={e=>setAdjust({...adjust,credits:e.target.value})}/></div><div><label className="zx-label">Reason (required)</label><input required minLength={5} maxLength={240} className="zx-input" value={adjust.reason} onChange={e=>setAdjust({...adjust,reason:e.target.value})}/></div><div><button disabled={busy} className="zx-btn-primary w-full">Apply adjustment</button></div></form>
        <p className="text-xs text-amber-700">Every adjustment is recorded in the immutable-style credit ledger and administrator audit history. Payment records cannot be edited here.</p>
        <h4 className="font-semibold">Credit ledger</h4><div className="overflow-x-auto"><table className="zx-table"><thead><tr><th>Date</th><th>Change</th><th>Status</th><th>Reason</th></tr></thead><tbody>{(record?.ledger||[]).map((x,i)=><tr key={i}><td>{x.created_at}</td><td>{Number(x.delta_milli||0)/1000}</td><td>{x.status}</td><td>{x.description}</td></tr>)}</tbody></table></div>
        <h4 className="font-semibold">Customer payment history</h4><div className="overflow-x-auto"><table className="zx-table"><thead><tr><th>Order</th><th>Amount</th><th>Transaction ID</th><th>Status</th><th>Date</th></tr></thead><tbody>{(record?.payments||[]).map((x,i)=><tr key={i}><td>{x.provider_order_id}</td><td>{money(x.amount)}</td><td>{x.txn_id||"—"}</td><td>{x.status}</td><td>{x.created_at}</td></tr>)}</tbody></table></div>
      </section>}
    </>}
    {tab==="payments"&&<div className="overflow-x-auto"><table className="zx-table"><thead><tr><th>Customer</th><th>Email</th><th>Order ID</th><th>Amount</th><th>Credits</th><th>Transaction ID</th><th>Status</th><th>Created</th><th>Credited</th></tr></thead><tbody>{payments.map((p,i)=><tr key={i}><td>{p.customer_name||p.user_id}</td><td>{p.customer_email}</td><td>{p.provider_order_id}</td><td>{money(p.amount)}</td><td>{Number(p.credits_milli||0)/1000}</td><td className="font-mono text-xs">{p.txn_id||"—"}</td><td>{p.status}</td><td>{p.created_at}</td><td>{p.credited_at||"—"}</td></tr>)}</tbody></table></div>}
    {tab==="offers"&&<form onSubmit={saveOffer} className={card+" grid md:grid-cols-2 gap-3"}><div className="md:col-span-2"><h3 className="font-semibold text-lg">Customer recharge bonus</h3><p className="text-sm text-slate-500">The bonus is applied only to new checkouts after these settings are saved.</p></div><div><label className="zx-label">Bonus threshold (₹)</label><input className="zx-input" type="number" min="0" step=".01" value={offer.threshold_inr} onChange={e=>setOffer({...offer,threshold_inr:e.target.value})}/></div><div><label className="zx-label">Bonus percentage (%)</label><input className="zx-input" type="number" min="0" max="100" step=".01" value={offer.bonus_percent} onChange={e=>setOffer({...offer,bonus_percent:e.target.value})}/></div><div><label className="zx-label">Minimum top-up (₹)</label><input className="zx-input" type="number" min="10" value={offer.minimum_topup_inr} onChange={e=>setOffer({...offer,minimum_topup_inr:e.target.value})}/></div><div><label className="zx-label">Maximum top-up (₹)</label><input className="zx-input" type="number" min="10" value={offer.maximum_topup_inr} onChange={e=>setOffer({...offer,maximum_topup_inr:e.target.value})}/></div><label className="flex gap-2 items-center"><input type="checkbox" checked={offer.enabled} onChange={e=>setOffer({...offer,enabled:e.target.checked})}/> Enable bonus offer</label><div className="md:col-span-2"><button className="zx-btn-primary" disabled={busy}>Save offer settings</button></div></form>}
    {tab==="catalog"&&<div className="space-y-2"><p className="text-sm text-slate-600">Live per-model prices from the official AICredits public model catalogue. These prices change; refresh before analysing a period.</p><div className="overflow-x-auto"><table className="zx-table"><thead><tr><th>Model</th><th>Model ID</th><th>Input ₹ / 1M</th><th>Output ₹ / 1M</th></tr></thead><tbody>{catalog.map(m=><tr key={m.id}><td>{m.name}</td><td className="font-mono text-xs">{m.id}</td><td>{money(m.input_per_million_inr)}</td><td>{money(m.output_per_million_inr)}</td></tr>)}</tbody></table></div></div>}
    {tab==="events"&&<div className="grid lg:grid-cols-2 gap-3"><section className={card}><h3 className="font-semibold">AICredits alerts</h3><p className="text-xs text-slate-500 mb-2">Low balance, zero balance and API-key budget alerts.</p>{(events.alerts||[]).map((a,i)=><div key={i} className="border-t py-2 text-sm"><b>{a.status}</b> · {a.received_at}<pre className="whitespace-pre-wrap text-xs">{JSON.stringify(a.payload,null,2)}</pre></div>)}{!events.alerts?.length&&<p className="text-sm text-slate-500">No alerts received yet.</p>}</section><section className={card}><h3 className="font-semibold">OpenTelemetry request spans</h3><p className="text-xs text-slate-500 mb-2">Only billing and performance metadata is retained. Prompt/reply text is not collected.</p>{(events.spans||[]).map((s,i)=><div key={i} className="border-t py-2 text-sm"><b>{s.name}</b> · {s.received_at}<pre className="whitespace-pre-wrap text-xs">{JSON.stringify(s.attributes,null,2)}</pre></div>)}{!events.spans?.length&&<p className="text-sm text-slate-500">No spans received yet.</p>}<div className="border-t mt-3 pt-3 text-sm"><b>Recent reported INR cost (up to 200 spans):</b> {money(events.telemetry_cost_inr_recent_200)}<p className="text-xs text-slate-500">{events.telemetry_cost_spans_with_inr||0} spans included. {events.telemetry_cost_note}</p></div></section><section className={card+" lg:col-span-2"}><h3 className="font-semibold">Render integration configuration</h3><p className="text-sm text-slate-600 mt-1">Set these environment variables on the ZEROAXIS backend in Render. Do not paste secrets into source code or the browser.</p><div className="mt-3 text-sm space-y-2"><p><b>AICREDITS_OTEL_INGEST_TOKEN</b> — a strong secret used as the Bearer token for OpenTelemetry exports.</p><p><b>AICREDITS_ALERT_WEBHOOK_SECRET</b> — a separate strong secret used in the alert webhook URL.</p><p><b>OpenTelemetry collector endpoint</b></p><code className="block break-all bg-slate-100 p-2 text-xs">https://zeroaxis.in/api/ai/admin/integrations/aicredits/otel/v1/traces</code><p><b>Alert webhook URL</b></p><code className="block break-all bg-slate-100 p-2 text-xs">https://zeroaxis.in/api/ai/admin/integrations/aicredits/alerts/&lt;YOUR_ALERT_SECRET&gt;</code><p className="text-xs text-amber-700">Configure the OTLP Authorization header as Bearer &lt;AICREDITS_OTEL_INGEST_TOKEN&gt;. Keep “Include prompt and reply text” disabled. The endpoint accepts metadata only and filters out prompt/reply attributes.</p></div></section></div>}
  </div>;
}
