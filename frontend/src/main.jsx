import React from "react";
import { createRoot } from "react-dom/client";
import App from "./App";
import "./style.css";

class AppErrorBoundary extends React.Component {
  constructor(props){super(props);this.state={failed:false};}
  static getDerivedStateFromError(){return {failed:true};}
  componentDidCatch(error){console.error("Lumora UI error:",error);}
  render(){
    if(this.state.failed)return <main style={{minHeight:"100vh",display:"grid",placeItems:"center",padding:24,fontFamily:"sans-serif",background:"#f7f4ed",color:"#263954"}}><section style={{maxWidth:560,textAlign:"center"}}><h1>Lumora could not load</h1><p>Refresh the page. If the problem continues, open the browser console and share the first red error with support.</p><button onClick={()=>window.location.reload()} style={{padding:"12px 20px",border:0,borderRadius:10,background:"#263954",color:"white",cursor:"pointer"}}>Refresh page</button></section></main>;
    return this.props.children;
  }
}

createRoot(document.getElementById("root")).render(<AppErrorBoundary><App /></AppErrorBoundary>);

// Remove stale application caches from earlier versions.
if ("serviceWorker" in navigator) {
  window.addEventListener("load", async () => {
    const registrations = await navigator.serviceWorker.getRegistrations();
    await Promise.all(registrations.map(registration => registration.unregister()));
    if ("caches" in window) {
      const keys = await caches.keys();
      await Promise.all(keys.map(key => caches.delete(key)));
    }
  });
}
