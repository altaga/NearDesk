"use client";

import React, { useState, useEffect } from "react";
import { Folder, FolderPlus, Upload, Pencil, Trash2, FileText, FilePlus, Save, CornerLeftUp, RefreshCw, FileCode, HardDrive } from "lucide-react";
import { fetchFiles, fetchFileContent, saveFileContent, makeFolder, deleteFilePath, renameFilePath, uploadFile } from "../../lib/api";
import { FileListing, FileContent } from "../../lib/types";

export const FilesView: React.FC = () => {
  const [currentPath, setCurrentPath] = useState<string>(".");
  const [listing, setListing] = useState<FileListing | null>(null);
  const [selectedFile, setSelectedFile] = useState<FileContent | null>(null);
  const [loading, setLoading] = useState<boolean>(false);
  const [fileLoading, setFileLoading] = useState<boolean>(false);
  const [draft, setDraft] = useState<string>("");
  const [status, setStatus] = useState<string>("");
  const [newName, setNewName] = useState<string>("");

  const joinPath = (dir: string, name: string) => (dir === "." || !dir ? name : `${dir}/${name}`);
  const dirty = !!selectedFile && draft !== selectedFile.content;
  // A file cut at 256KB must not be saved back: it would overwrite the rest of it.
  const editable = !!selectedFile && !selectedFile.truncated;

  const save = async () => {
    if (!selectedFile || !editable) return;
    setStatus("Saving...");
    const ok = await saveFileContent(selectedFile.path, draft);
    if (ok) {
      setSelectedFile({ ...selectedFile, content: draft, size: new Blob([draft]).size });
      setStatus("Saved on the board.");
    } else {
      setStatus("The board did not save the file.");
    }
  };

  const fail = (r: { ok: boolean; error?: string }, done: string) => setStatus(r.ok ? done : `Failed: ${r.error}`);

  const newFolder = async () => {
    const name = window.prompt("New folder name");
    if (!name?.trim()) return;
    const r = await makeFolder(joinPath(currentPath, name.trim()));
    fail(r, `Created folder ${name.trim()}.`);
    if (r.ok) await loadDirectory(currentPath);
  };

  const renameEntry = async (entryName: string) => {
    const next = window.prompt(`Rename ${entryName} to`, entryName);
    if (!next?.trim() || next === entryName) return;
    const r = await renameFilePath(joinPath(currentPath, entryName), next.trim());
    fail(r, `Renamed to ${next.trim()}.`);
    if (r.ok) {
      if (selectedFile?.name === entryName) setSelectedFile(null);
      await loadDirectory(currentPath);
    }
  };

  const deleteEntry = async (entry: { name: string; type: string }) => {
    if (!window.confirm(`Delete ${entry.type === "dir" ? "folder" : "file"} "${entry.name}" from the board? This cannot be undone.`)) return;
    const r = await deleteFilePath(joinPath(currentPath, entry.name));
    fail(r, `Deleted ${entry.name}.`);
    if (r.ok) {
      if (selectedFile?.name === entry.name) setSelectedFile(null);
      await loadDirectory(currentPath);
    }
  };

  const onUpload = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const files = Array.from(e.target.files || []);
    e.target.value = "";
    let ok = 0;
    for (const f of files) {
      const r = await uploadFile(joinPath(currentPath, f.name), f);
      if (r.ok) ok++;
      else setStatus(`Failed to upload ${f.name}: ${r.error}`);
    }
    if (ok) setStatus(`Uploaded ${ok} file${ok > 1 ? "s" : ""}.`);
    await loadDirectory(currentPath);
  };

  const createFile = async (e: React.FormEvent) => {
    e.preventDefault();
    const name = newName.trim();
    if (!name || name.includes("/") || name.includes("..")) {
      setStatus("Use a plain file name (no folders or '..').");
      return;
    }
    const path = joinPath(currentPath, name);
    if (!(await saveFileContent(path, ""))) {
      setStatus("The board did not create the file.");
      return;
    }
    setNewName("");
    await loadDirectory(currentPath);
    const created = await fetchFileContent(path);
    if (created && created.ok) {
      setSelectedFile(created);
      setDraft(created.content);
      setStatus(`Created ${name}.`);
    }
  };

  const loadDirectory = async (path: string) => {
    setLoading(true);
    const data = await fetchFiles(path);
    if (data && data.ok) {
      setListing(data);
      setCurrentPath(data.relative_path);
    }
    setLoading(false);
  };

  useEffect(() => {
    loadDirectory(".");
  }, []);

  const handleOpenEntry = async (entry: { name: string; type: "dir" | "file" }) => {
    if (entry.type === "dir") {
      const nextPath = currentPath === "." ? entry.name : `${currentPath}/${entry.name}`;
      setSelectedFile(null);
      await loadDirectory(nextPath);
    } else {
      setFileLoading(true);
      const filePath = currentPath === "." ? entry.name : `${currentPath}/${entry.name}`;
      const content = await fetchFileContent(filePath);
      if (content && content.ok) {
        setSelectedFile(content);
        setDraft(content.content);
        setStatus("");
      }
      setFileLoading(false);
    }
  };

  const handleGoUp = async () => {
    if (currentPath === "." || !currentPath) return;
    const parts = currentPath.split("/").filter(Boolean);
    parts.pop();
    const parent = parts.length === 0 ? "." : parts.join("/");
    setSelectedFile(null);
    await loadDirectory(parent);
  };

  const formatSize = (bytes: number) => {
    if (bytes < 1024) return `${bytes} B`;
    if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
    return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
  };

  return (
    <div className="flex-1 min-h-0 grid grid-cols-12 gap-3 h-full">
      {/* File Browser Sidebar */}
      <div className="col-span-5 bg-[#101216] border border-[#1E222A] rounded p-3 flex flex-col gap-2.5 h-full min-h-0">
        {/* Navigation & Breadcrumbs Header */}
        <div className="flex items-center justify-between border-b border-[#1A1D24] pb-2">
          <div className="flex items-center gap-1.5 overflow-hidden text-xs font-mono">
            <HardDrive className="w-3.5 h-3.5 text-[#00EC97] shrink-0" />
            <span className="text-[#EDEDEF] truncate">{listing?.path || "/"}</span>
          </div>
          <div className="flex items-center gap-1">
            {currentPath !== "." && (
              <button
                onClick={handleGoUp}
                title="Go to parent directory"
                className="p-1 text-[#7E8492] hover:text-[#EDEDEF] bg-[#14171E] rounded border border-[#1E222A]"
              >
                <CornerLeftUp className="w-3 h-3" />
              </button>
            )}
            <button
              onClick={() => loadDirectory(currentPath)}
              title="Refresh directory"
              className="p-1 text-[#7E8492] hover:text-[#00EC97] bg-[#14171E] rounded border border-[#1E222A]"
            >
              <RefreshCw className={`w-3 h-3 ${loading ? "animate-spin" : ""}`} />
            </button>
          </div>
        </div>

        <form onSubmit={createFile} className="flex items-center gap-1.5">
          <input
            value={newName}
            onChange={(e) => setNewName(e.target.value)}
            placeholder="new-file.py"
            aria-label="New file name"
            className="flex-1 bg-[#090A0D] border border-[#1E222A] rounded px-2 py-1 text-[11px] font-mono text-[#EDEDEF] focus:border-[#00EC97]"
          />
          <button type="button" onClick={newFolder} title="New folder" aria-label="New folder" className="p-1.5 text-[#7E8492] hover:text-[#00EC97] bg-[#14171E] rounded border border-[#1E222A]">
            <FolderPlus className="w-3.5 h-3.5" />
          </button>
          <label title="Upload files" aria-label="Upload files" className="p-1.5 text-[#7E8492] hover:text-[#00EC97] bg-[#14171E] rounded border border-[#1E222A] cursor-pointer">
            <Upload className="w-3.5 h-3.5" />
            <input type="file" multiple className="hidden" onChange={onUpload} data-testid="upload-input" />
          </label>
          <button type="submit" title="Create file in this folder" className="p-1.5 text-[#7E8492] hover:text-[#00EC97] bg-[#14171E] rounded border border-[#1E222A]">
            <FilePlus className="w-3.5 h-3.5" />
          </button>
        </form>

        {/* Entries List */}
        <div className="flex-1 overflow-y-auto pr-0.5 flex flex-col gap-1 text-[11px] font-mono">
          {listing?.entries?.length === 0 ? (
            <div className="text-center py-8 text-[#6B7280]">Directory is empty</div>
          ) : (
            listing?.entries?.map((entry) => (
              <div
                key={entry.name}
                onClick={() => handleOpenEntry(entry)}
                className={`flex items-center justify-between p-2 rounded cursor-pointer transition-colors border ${
                  selectedFile?.name === entry.name
                    ? "bg-[#14171E] border-[#00EC97]/40 text-[#EDEDEF]"
                    : "bg-[#090A0D] border-transparent hover:border-[#1E222A] text-[#9CA3AF] hover:text-[#EDEDEF]"
                }`}
              >
                <div className="flex items-center gap-2 overflow-hidden pr-2">
                  {entry.type === "dir" ? (
                    <Folder className="w-3.5 h-3.5 text-[#00EC97] shrink-0" />
                  ) : (
                    <FileCode className="w-3.5 h-3.5 text-[#7E8492] shrink-0" />
                  )}
                  <span className="truncate">{entry.name}</span>
                </div>
                <span className="flex items-center gap-1.5 shrink-0">
                  <span className="text-[10px] text-[#555C6E]">{entry.type === "dir" ? "dir" : formatSize(entry.size)}</span>
                  <button title={`Rename ${entry.name}`} aria-label={`Rename ${entry.name}`} onClick={(ev) => { ev.stopPropagation(); renameEntry(entry.name); }} className="text-[#555C6E] hover:text-[#EDEDEF]"><Pencil className="w-3 h-3" /></button>
                  <button title={`Delete ${entry.name}`} aria-label={`Delete ${entry.name}`} onClick={(ev) => { ev.stopPropagation(); deleteEntry(entry); }} className="text-[#555C6E] hover:text-red-400"><Trash2 className="w-3 h-3" /></button>
                </span>
              </div>
            ))
          )}
        </div>
      </div>

      {/* Code / File Viewer */}
      <div className="col-span-7 bg-[#101216] border border-[#1E222A] rounded p-3 flex flex-col gap-2 h-full min-h-0">
        <div className="flex items-center justify-between border-b border-[#1A1D24] pb-2 text-xs font-mono">
          <div className="flex items-center gap-2">
            <FileText className="w-3.5 h-3.5 text-[#00EC97]" />
            <span className="text-[#EDEDEF] font-medium truncate">
              {selectedFile ? selectedFile.name : "No file selected"}
            </span>
          </div>
          {selectedFile && (
            <div className="flex items-center gap-2">
              <span className="text-[10px] text-[#6B7280]">
                {formatSize(selectedFile.size)} {selectedFile.truncated ? "(Truncated at 256KB: read only)" : ""}
              </span>
              {editable && (
                <button
                  onClick={save}
                  disabled={!dirty}
                  className="flex items-center gap-1 px-2 py-1 rounded border border-[#1E222A] text-[#EDEDEF] disabled:opacity-40 hover:border-[#00EC97]/40"
                >
                  <Save className="w-3 h-3" />
                  <span>{dirty ? "Save" : "Saved"}</span>
                </button>
              )}
            </div>
          )}
        </div>

        {status && <div role="status" className="text-[10px] font-mono text-[#00EC97]">{status}</div>}
        <div className="flex-1 bg-[#090A0D] border border-[#1A1D24] rounded p-3 overflow-y-auto text-[11px] font-mono text-[#9CA3AF] leading-relaxed">
          {fileLoading ? (
            <div className="flex items-center justify-center h-full text-[#6B7280]">
              <RefreshCw className="w-4 h-4 animate-spin mr-2 text-[#00EC97]" />
              Reading file from board disk...
            </div>
          ) : selectedFile ? (
            <textarea
              aria-label="File content"
              value={draft}
              readOnly={!editable}
              onChange={(e) => {
                setDraft(e.target.value);
                setStatus("");
              }}
              spellCheck={false}
              className="w-full h-full min-h-[200px] bg-transparent resize-none outline-none focus-visible:outline-2 focus-visible:outline-[#00EC97] focus-visible:outline-offset-2 whitespace-pre font-mono text-[11px] text-[#9CA3AF] leading-relaxed"
            />
          ) : (
            <div className="flex flex-col items-center justify-center h-full text-center text-[#555C6E] gap-1">
              <Folder className="w-6 h-6 text-[#1E222A]" />
              <span>Select a file from the workspace tree to inspect source code.</span>
            </div>
          )}
        </div>
      </div>
    </div>
  );
};
