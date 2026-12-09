# Multiplayer Testing

## Steam and non-Steam transports

Broforce uses `SteamLayer` only when a Steam client is running and logged in. Otherwise (GOG builds, Steam closed) all play, offline included, runs on `FuckNetLayer`, with `Connect.IsHost` true offline: Lidgren UDP through Free Lives' matchmaking server, which is no longer supported, so online play on GOG doesn't work.

- Online play and achievements need a game launched with Steam running, and a game started without Steam can't host or join an online test.
- A `FuckNetLayer` pass exercises PID registration, the level-load handshake and RPC routing, but not Steam's receive, chunking or lobby code.

## Online tests with a second player

Testing a mod online with a real second player needs the Steam build and two Steam clients on two accounts that each own Broforce, and a third account for a third instance.

- Valve supports one running Steam client per OS; two OS users on Linux may work, unsupported.
- Family Sharing lets two accounts play one game at once only if the family owns two copies.
- Steam refuses a second Broforce under one account: the second launch logs `WaitingPrevProcess` and starts nothing.
- `+connect_lobby` on the command line can't join: the Intro scene parses it before Steam is initialized at the main menu, so the join goes to `FuckNetLayer`, and the invite flag stops the main menu from resetting the layer.
- A Steam invite doesn't join an unmodded game, so a peer without the mod under test runs a minimal UMM mod that calls `Connect.Layer.JoinLobby(new SteamLayer.SteamGameInfo(new CSteamID(id)), -1, null, null)` once the main menu is up.

## Local co-op

Local co-op is the way to test a second bro on one machine, but it exercises no online code (no RPC, no remote client).

- Keyboard players 3 and 4 have no keys until bound in the game's keyboard controls menu.
- A player can join during a level only in a normal campaign, Explosion Run or Deathmatch (`GameModeController.AllowPlayerDropIn`), not in Race, BroDown, SuicideHorde or an IronBro campaign.

## Judging a two-machine result

- Before judging a result, confirm the Steam P2P link is healthy: `SteamNetworking.GetP2PSessionState` reports it active with no `m_eP2PSessionError`, and the other member's packets keep arriving. The game drops a player whose P2P link errors (`P2PSessionConnectFail`, and `Connect.ClearDCPlayers` every 30 s) and logs nothing, so a round that lost its link proves nothing. A liveness check says nothing about throughput.
- To see what a peer is sent, postfix the private static `RPCBatcher.QueueSend(PID, RPCObject)`, which runs once per target PID for every RPC; a non-admin RPC to a peer whose handshake isn't done is dropped there. A `StaticRPCObject`'s `classType` names the class whose method runs on that peer, and `Registry.SyncedWith` after `Registry.RecieveSync` marks a finished join sync.
