// Same-origin Studio session. The password gate runs before the HTML is served.
export const shopMode = import.meta.env?.MODE === "shop";
export const session = {auth: {async signOut() {
  await fetch("/api/auth/logout", {method:"POST"});
  location.replace("/");
}}};
export function shopClient() {
  return async (path, method="GET", body, key=crypto.randomUUID()) => {
    const headers = {};
    if (method !== "GET") headers["Idempotency-Key"] = key;
    if (body && !(body instanceof FormData)) {
      headers["Content-Type"]="application/json";
      body=JSON.stringify(body);
    }
    const res=await fetch("/api/shared"+path,{method,headers,body});
    if (!res.ok) {
      const data=await res.json().catch(()=>({}));
      const message=Array.isArray(data.detail) ? data.detail.map(x=>x.msg).join(" ") :
        data.detail?.message || data.detail || "Could not save. Check your connection.";
      throw Object.assign(Error(res.status===401?"Sign in again in another tab, then retry.":message),
        {status:res.status,code:res.status===409?"revision_conflict":data.code});
    }
    return res.headers.get("content-type")?.includes("application/json") ? res.json() : res;
  };
}
