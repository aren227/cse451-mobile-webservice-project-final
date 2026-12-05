// 메뉴: 선택한 시나리오 JSON 실행 / Assets/Scenarios의 S*.json 차례로 실행 (정상 종료되면 다음 것, 실패·Stop이면 큐 중단)
using System.Collections.Generic;
using System.IO;
using System.Linq;
using UnityEditor;
using UnityEditor.SceneManagement;
using UnityEngine;

namespace CSE451.EditorTools
{
    [InitializeOnLoad]
    public static class ScenarioMenu
    {
        const string QueueKey = "CSE451.ScenarioQueue";
        const string ScenarioDir = "Assets/Scenarios";

        static ScenarioMenu()
        {
            EditorApplication.playModeStateChanged += OnPlayModeChanged;
        }

        [MenuItem("CSE451/Run Selected Scenario", priority = 10)]
        static void RunSelected()
        {
            var ta = Selection.activeObject as TextAsset;
            string path = ta != null ? AssetDatabase.GetAssetPath(ta) : null;
            if (path == null || !path.EndsWith(".json"))
            {
                EditorUtility.DisplayDialog("CSE451", "Project 창에서 Assets/Scenarios/*.json 을 선택하세요.", "확인");
                return;
            }
            SessionState.EraseString(QueueKey);
            Run(path);
        }

        [MenuItem("CSE451/Run All Scenarios (S*.json)", priority = 11)]
        static void RunAll()
        {
            var list = AssetDatabase.FindAssets("t:TextAsset", new[] { ScenarioDir })
                .Select(AssetDatabase.GUIDToAssetPath)
                .Where(p => p.EndsWith(".json") && Path.GetFileName(p).StartsWith("S"))
                .OrderBy(p => p).ToList();
            if (list.Count == 0) { EditorUtility.DisplayDialog("CSE451", "Assets/Scenarios/S*.json 이 없습니다.", "확인"); return; }
            if (!EditorUtility.DisplayDialog("CSE451", "차례로 실행:\n" + string.Join("\n", list) + "\n\n시간이 걸립니다 (600초 시나리오당 몇 분). 중간에 Stop하면 큐도 멈춥니다.", "시작", "취소")) return;
            SessionState.SetString(QueueKey, string.Join("|", list.Skip(1)));
            Run(list[0]);
        }

        static void Run(string scenarioPath)
        {
            if (EditorApplication.isPlaying) return;
            var runner = Object.FindAnyObjectByType<ScenarioRunner>();
            if (runner == null)
            {
                if (File.Exists(CityBlockoutBuilder.ScenePath)) EditorSceneManager.OpenScene(CityBlockoutBuilder.ScenePath);
                runner = Object.FindAnyObjectByType<ScenarioRunner>();
            }
            if (runner == null) { EditorUtility.DisplayDialog("CSE451", "ScenarioRunner가 없습니다. CSE451/Build City Blockout 먼저.", "확인"); return; }
            var ta = AssetDatabase.LoadAssetAtPath<TextAsset>(scenarioPath);
            Undo.RecordObject(runner, "Set scenario");
            runner.scenario = ta;
            runner.scenarioPathOverride = "";
            runner.stopPlayModeWhenDone = true;
            EditorUtility.SetDirty(runner);
            EditorSceneManager.SaveScene(runner.gameObject.scene);
            Debug.Log("[CSE451] 시나리오 실행: " + scenarioPath);
            SessionState.SetBool(ScenarioRunner.LastRunOkKey, false); // 이전 실행 결과가 남지 않게
            EditorApplication.isPlaying = true;
        }

        static void OnPlayModeChanged(PlayModeStateChange s)
        {
            if (s != PlayModeStateChange.EnteredEditMode) return;
            string q = SessionState.GetString(QueueKey, "");
            if (string.IsNullOrEmpty(q)) return;
            // 방금 시나리오가 정상 종료(ScenarioRunner.FinishRecording)됐을 때만 다음으로. 실패·수동 Stop이면 큐를 비움
            if (!SessionState.GetBool(ScenarioRunner.LastRunOkKey, false))
            {
                SessionState.EraseString(QueueKey);
                Debug.LogWarning("[CSE451] 시나리오가 정상 종료되지 않아 남은 큐를 취소함: " + q.Replace("|", ", "));
                return;
            }
            var rest = q.Split('|').Where(x => x.Length > 0).ToList();
            if (rest.Count == 0) { SessionState.EraseString(QueueKey); return; }
            SessionState.SetString(QueueKey, string.Join("|", rest.Skip(1)));
            string next = rest[0];
            EditorApplication.delayCall += () => Run(next);
        }

        [MenuItem("CSE451/Cancel Scenario Queue", priority = 12)]
        static void Cancel() => SessionState.EraseString(QueueKey);
    }
}
