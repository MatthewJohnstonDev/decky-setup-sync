import React from "react";
import { ModalRoot } from "@decky/ui";
import { Styles } from "./styles";

interface Props {
  /** Use the name of the row or button that opened it. */
  title: string;
  help?: React.ReactNode;
  closeModal?: () => void;
  children: React.ReactNode;
}

/** Steam may open a dialog in another window, so it brings its own styles. */
export const Modal: React.FC<Props> = ({ title, help, closeModal, children }) => (
  <ModalRoot onCancel={closeModal} closeModal={closeModal}>
    <Styles />
    <div className="dks-modal">
      <h2>{title}</h2>
      {help && <p>{help}</p>}
      {children}
    </div>
  </ModalRoot>
);
