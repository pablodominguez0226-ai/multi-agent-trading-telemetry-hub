import React, { useCallback, useEffect, useState } from "react";
import TopBar from "./components/TopBar";
import SidePanel from "./components/SidePanel";
import PixelTradingFloor from "./components/PixelTradingFloor";
import { ROOMS, ROOM_ORDER } from "./config/rooms";
import { useRoomTelemetry } from "./hooks/useRoomTelemetry";

function readInitialPromo() {
  const params = new URLSearchParams(window.location.search);
  return params.get("promo") === "1";
}

function readInitialRoom() {
  const params = new URLSearchParams(window.location.search);
  const r = params.get("room");
  return r && ROOMS[r] ? r : "btc";
}

function readInitialViewMode() {
  const params = new URLSearchParams(window.location.search);
  if (params.get("view") === "vertical") return "vertical";
  if (typeof window !== "undefined" && window.innerHeight > window.innerWidth * 1.1) {
    return "vertical";
  }
  return "landscape";
}

export default function App() {
  const [activeRoom, setActiveRoom] = useState(readInitialRoom);
  const [viewMode, setViewMode] = useState(readInitialViewMode);
  const [promoMode, setPromoMode] = useState(readInitialPromo);
  const [selectedAgent, setSelectedAgent] = useState(null);
  const [chatLogsByRoom, setChatLogsByRoom] = useState({
    btc: [],
    synth: [],
    gold: [],
  });

  const { roomsData } = useRoomTelemetry();
  const roomConfig = ROOMS[activeRoom] || ROOMS.btc;
  const currentState = roomsData[activeRoom];

  useEffect(() => {
    const url = new URL(window.location.href);
    if (promoMode) url.searchParams.set("promo", "1");
    else url.searchParams.delete("promo");
    if (viewMode === "vertical") url.searchParams.set("view", "vertical");
    else url.searchParams.delete("view");
    url.searchParams.set("room", activeRoom);
    window.history.replaceState({}, "", url.toString());
  }, [promoMode, viewMode, activeRoom]);

  // Keyboard shortcuts [1], [2], [3] to switch rooms
  useEffect(() => {
    const onKeyDown = (e) => {
      if (e.target && (e.target.tagName === "INPUT" || e.target.tagName === "TEXTAREA")) return;
      const idx = Number(e.key);
      if (idx >= 1 && idx <= ROOM_ORDER.length) {
        setActiveRoom(ROOM_ORDER[idx - 1]);
        setSelectedAgent(null);
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, []);

  const handleSelectRoom = (roomId) => {
    setActiveRoom(roomId);
    setSelectedAgent(null);
  };

  const handleEmitChatLog = useCallback(
    (entry) => {
      setChatLogsByRoom((prev) => {
        const list = prev[activeRoom] || [];
        const last = list[list.length - 1];
        if (last && last.agentId === entry.agentId && last.text === entry.text) {
          return prev;
        }
        const nextList = [...list, entry].slice(-60);
        return { ...prev, [activeRoom]: nextList };
      });
    },
    [activeRoom]
  );

  const activeChatLogs = chatLogsByRoom[activeRoom] || [];
  const currentAgents = Array.isArray(currentState?.agents) ? currentState.agents : [];
  const liveSelectedAgent = selectedAgent
    ? currentAgents.find((a) => a?.id === selectedAgent.id) || selectedAgent
    : null;

  return (
    <div className="flex h-screen w-screen flex-col overflow-hidden bg-[#07090f]">
      <TopBar
        activeRoom={activeRoom}
        onSelectRoom={handleSelectRoom}
        roomsData={roomsData}
        viewMode={viewMode}
        onSelectViewMode={setViewMode}
        promoMode={promoMode}
        onTogglePromo={() => setPromoMode((v) => !v)}
      />

      <main
        className={`flex flex-1 overflow-hidden ${
          viewMode === "vertical" ? "flex-col" : "flex-col lg:flex-row"
        }`}
      >
        <div className="min-h-0 flex-1 overflow-hidden">
          <PixelTradingFloor
            activeRoom={activeRoom}
            roomState={currentState}
            selectedAgentId={liveSelectedAgent?.id || null}
            onSelectAgent={setSelectedAgent}
            onEmitChatLog={handleEmitChatLog}
            promoMode={promoMode}
            viewMode={viewMode}
          />
        </div>

        <SidePanel
          roomConfig={roomConfig}
          roomState={currentState}
          promoMode={promoMode}
          viewMode={viewMode}
          selectedAgent={liveSelectedAgent}
          onClearAgent={() => setSelectedAgent(null)}
          chatLogs={activeChatLogs}
        />
      </main>
    </div>
  );
}
