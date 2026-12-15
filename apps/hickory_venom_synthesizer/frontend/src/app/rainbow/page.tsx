"use client";

import { useState } from 'react';

export default function RainbowGif() {
  const [color1, setColor1] = useState('#ff0000');
  const [color2, setColor2] = useState('#0000ff');
  const [asmOutput, setAsmOutput] = useState('');
  const [loading, setLoading] = useState(false);

  const handleCompile = async () => {
    setLoading(true);
    try {
      const response = await fetch('http://localhost:8000/api/rainbow/compile', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ color_start: color1, color_end: color2, lines: 224 })
      });
      const data = await response.json();
      setAsmOutput(data.asm_code);
    } catch (e) {
      console.error(e);
      setAsmOutput("; Network Error: Backend offline.");
    }
    setLoading(false);
  };

  return (
    <main className="flex h-screen bg-neutral-950 text-white font-sans overflow-hidden">
      
      {/* Left Panel: Visual Editor */}
      <div className="w-1/2 p-10 flex flex-col border-r border-neutral-800 bg-black">
        <h1 className="text-3xl font-bold mb-2 tracking-tight text-transparent bg-clip-text bg-gradient-to-r from-pink-500 via-purple-500 to-cyan-500">
          Rainbow.gif
        </h1>
        <p className="text-neutral-500 mb-8 text-sm">
          SNES Copperlist Compiler. Visual Gradient to cycle-accurate HDMA Assembly.
        </p>

        <div className="space-y-6 flex-grow">
          <div>
            <label className="block text-sm font-bold text-neutral-400 mb-2">Start Color (Top)</label>
            <input 
              type="color" 
              value={color1} 
              onChange={(e) => setColor1(e.target.value)}
              className="w-full h-12 bg-neutral-900 border-none cursor-pointer rounded"
            />
          </div>
          <div>
            <label className="block text-sm font-bold text-neutral-400 mb-2">End Color (Bottom)</label>
            <input 
              type="color" 
              value={color2} 
              onChange={(e) => setColor2(e.target.value)}
              className="w-full h-12 bg-neutral-900 border-none cursor-pointer rounded"
            />
          </div>

          <div className="mt-8 border border-neutral-800 rounded p-4">
            <h3 className="text-xs uppercase text-neutral-500 mb-4 tracking-widest">SNES Screen Preview (224px)</h3>
            <div 
              className="w-full h-48 rounded"
              style={{ background: `linear-gradient(to bottom, ${color1}, ${color2})` }}
            ></div>
          </div>
        </div>
        
        <button 
          onClick={handleCompile}
          disabled={loading}
          className="mt-6 w-full bg-gradient-to-r from-pink-600 to-purple-600 hover:from-pink-500 hover:to-purple-500 disabled:opacity-50 text-white py-4 rounded font-bold tracking-widest shadow-lg shadow-purple-900/20 transition-all"
        >
          {loading ? "COMPILING COPPERLIST..." : "GENERATE ASAR CODE"}
        </button>
      </div>

      {/* Right Panel: Output Code */}
      <div className="w-1/2 bg-[#1e1e1e] p-6 flex flex-col relative">
        <h2 className="text-xs font-bold uppercase tracking-widest text-neutral-500 mb-4">
          Asar Output
        </h2>
        <textarea
          readOnly
          className="flex-grow w-full bg-[#1e1e1e] text-emerald-400 font-mono text-sm focus:outline-none resize-none"
          value={asmOutput || "; Awaiting Compilation..."}
        />
      </div>

    </main>
  );
}
