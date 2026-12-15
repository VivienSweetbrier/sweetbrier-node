"use client";

import { useState } from 'react';

export default function Home() {
  const [inputText, setInputText] = useState('');
  // eslint-disable-next-line @typescript-eslint/no-explicit-any
  const [documentData, setDocumentData] = useState<any>(null);
  const [loading, setLoading] = useState(false);
  const [exporting, setExporting] = useState(false);

  const handleSynthesize = async () => {
    setLoading(true);
    // Call our Python FastAPI backend
    try {
      const response = await fetch('http://localhost:8000/api/synthesize', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ natural_language: inputText })
      });
      if (!response.ok) {
        const errorData = await response.json();
        alert("Synthesizer Error: " + errorData.detail);
        setLoading(false);
        return;
      }
      const data = await response.json();
      setDocumentData(data);
    } catch (e) {
      console.error(e);
      alert("Network Error: Could not reach the API.");
    }
    setLoading(false);
  };

  const handleExportPdf = async () => {
    if (!documentData) return;
    setExporting(true);
    try {
      const response = await fetch('http://localhost:8000/api/export-pdf', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(documentData),
      });
      if (!response.ok) {
        const errorData = await response.json();
        alert("PDF Export Error: " + errorData.detail);
        setExporting(false);
        return;
      }
      const blob = await response.blob();
      const url = window.URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = 'offer.pdf';
      document.body.appendChild(a);
      a.click();
      a.remove();
      window.URL.revokeObjectURL(url);
    } catch (e) {
      console.error(e);
      alert("Network Error: Could not reach PDF export endpoint.");
    }
    setExporting(false);
  };

  return (
    <main className="flex h-screen bg-neutral-900 text-white font-sans overflow-hidden">
      
      {/* Left Panel: Command Input */}
      <div className="w-1/2 p-10 flex flex-col border-r border-neutral-800">
        <h1 className="text-3xl font-bold mb-2 tracking-tight text-white/90">
          Hickory Venom <span className="text-emerald-500">Synthesizer</span>
        </h1>
        <p className="text-neutral-400 mb-8 text-sm">
          Deterministic Document Pipeline. Natural Language to Legally Binding PDF.
        </p>

        <textarea 
          className="flex-grow w-full bg-neutral-800 rounded-xl p-6 text-lg focus:outline-none focus:ring-2 focus:ring-emerald-500/50 resize-none transition-all placeholder:text-neutral-600"
          placeholder="e.g., Draft a full-price offer for 123 Wellington Crescent with a 5-day financing contingency and a 10% deposit."
          value={inputText}
          onChange={(e) => setInputText(e.target.value)}
        />
        
        <button 
          onClick={handleSynthesize}
          disabled={loading || !inputText}
          className="mt-6 w-full bg-emerald-600 hover:bg-emerald-500 disabled:bg-neutral-800 text-white py-4 rounded-xl font-semibold transition-all shadow-lg shadow-emerald-900/20"
        >
          {loading ? "Synthesizing Architecture..." : "Synthesize Contract"}
        </button>
      </div>

      {/* Right Panel: Document Preview */}
      <div className="w-1/2 bg-neutral-950 p-10 flex flex-col relative">
        <h2 className="text-sm font-bold uppercase tracking-widest text-neutral-500 mb-6">
          Live Document Preview
        </h2>
        
        {documentData ? (
          <div className="flex-grow bg-white text-black p-10 rounded shadow-2xl overflow-y-auto">
            <h1 className="text-2xl font-bold text-center mb-10 border-b pb-4">OFFER TO PURCHASE REAL ESTATE</h1>
            
            <div className="space-y-6 text-sm">
              <p><strong>BUYER(S):</strong> {documentData.buyer_names?.join(", ")}</p>
              <p><strong>PROPERTY ADDRESS:</strong> {documentData.property_address}</p>
              
              <div className="bg-neutral-100 p-4 border border-neutral-300">
                <p className="text-lg">
                  <strong>PURCHASE PRICE:</strong>{" "}
                  {documentData.purchase_price > 0
                    ? `$${documentData.purchase_price.toLocaleString()}`
                    : "Full List Price (TBD)"}
                </p>
                <p><strong>DEPOSIT AMOUNT:</strong> ${documentData.deposit_amount?.toLocaleString()}</p>
                <p><strong>CLOSING DATE:</strong> {documentData.closing_date}</p>
              </div>

              <div>
                <h3 className="font-bold text-lg mb-2 mt-8 border-b pb-2">CONTINGENCIES</h3>
                {documentData.contingencies?.length > 0 ? (
                  <ul className="list-disc pl-5 space-y-2">
                    {/* eslint-disable-next-line @typescript-eslint/no-explicit-any */}
                    {documentData.contingencies.map((c: any, i: number) => (
                      <li key={i}><strong>{c.type}</strong> ({c.duration_days} days) {c.details ? `- ${c.details}` : ''}</li>
                    ))}
                  </ul>
                ) : (
                  <p>None specified.</p>
                )}
              </div>

              {documentData.special_clauses?.length > 0 && (
                <div>
                  <h3 className="font-bold text-lg mb-2 mt-8 border-b pb-2">SPECIAL CLAUSES</h3>
                  <ul className="list-disc pl-5 space-y-2">
                    {documentData.special_clauses.map((clause: string, i: number) => (
                      <li key={i}>{clause}</li>
                    ))}
                  </ul>
                </div>
              )}
            </div>
            
            <div className="mt-20 flex justify-end">
              <button
                onClick={handleExportPdf}
                disabled={exporting}
                className="bg-black hover:bg-neutral-800 disabled:opacity-50 text-white px-6 py-2 shadow font-bold text-sm"
              >
                {exporting ? "GENERATING PDF..." : "EXPORT TO PDF"}
              </button>
            </div>
          </div>
        ) : (
          <div className="flex-grow flex items-center justify-center border-2 border-dashed border-neutral-800 rounded">
            <p className="text-neutral-600 font-mono text-sm">AWAITING INGESTION</p>
          </div>
        )}
      </div>

    </main>
  );
}
