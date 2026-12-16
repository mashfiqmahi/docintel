"use client";
import Link from "next/link";

export default function Nav() {
  const logout = () => {
    localStorage.removeItem("token");
    window.location.href = "/";
  };
  return (
    <nav>
      <b>DocIntel</b>
      <Link href="/">Documents</Link>
      <Link href="/search">Search</Link>
      <button className="link" onClick={logout}>Logout</button>
    </nav>
  );
}
