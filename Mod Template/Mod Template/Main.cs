using System;
using System.Reflection;
using HarmonyLib;
using UnityEngine;
using UnityModManagerNet;

namespace Mod_Template
{
    internal static class Main
    {
        public static UnityModManager.ModEntry mod;
        public static bool enabled;
        public static Settings settings;

        private static bool Load( UnityModManager.ModEntry modEntry )
        {
            modEntry.OnGUI = OnGUI;
            modEntry.OnSaveGUI = OnSaveGUI;
            modEntry.OnToggle = OnToggle;
            settings = Settings.Load<Settings>( modEntry );
            Harmony harmony = new Harmony( modEntry.Info.Id );
            Assembly assembly = Assembly.GetExecutingAssembly();
            harmony.PatchAll( assembly );
            mod = modEntry;

            return true;
        }

        private static void OnGUI( UnityModManager.ModEntry modEntry )
        {
            if ( GUILayout.Button( "Button 1", GUILayout.Width( 100 ) ) )
            {
                Log( "Button 1 Pressed" );
                settings.count++;
            }

            GUILayout.Label( "Button 1 Pressed: " + settings.count + " times" );
        }

        private static void OnSaveGUI( UnityModManager.ModEntry modEntry )
        {
            settings.Save( modEntry );
        }

        private static bool OnToggle( UnityModManager.ModEntry modEntry, bool value )
        {
            enabled = value;
            return true;
        }

        public static void Log( String str )
        {
            mod.Logger.Log( str );
        }
    }

    public class Settings : UnityModManager.ModSettings
    {
        public int count = 0;

        public override void Save( UnityModManager.ModEntry modEntry )
        {
            Save( this, modEntry );
        }
    }

    [HarmonyPatch( typeof( Player ), "GetInput" )]
    internal static class Player_GetInput_Patch
    {
        public static void Prefix( Player __instance, ref bool buttonGesture )
        {
            if ( !Main.enabled )
            {
                return;
            }
            if ( buttonGesture )
            {
                Main.Log( "Player taunted" );
            }
        }
    }
}
